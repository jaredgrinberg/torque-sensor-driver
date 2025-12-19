"""
ADS1256 Torque Sensor Calibration and Reader

Reads ADS1256 ADC data from shared memory, applies calibration,
and provides calibrated torque values.

Reads from shared memory created by serial_acquisition_and_plot_4ch.py

Author: Jared Grinberg and Alex Shao
"""

import os
import sys
import signal
import time
import traceback
import numpy as np
from multiprocessing import shared_memory

# Add the parent directory to the path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from calibration import calibrate_single_sensor, get_distance_from_user, load_calibration_from_file, save_calibration_to_file

# Configuration
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SHM_NAME = "ads1256_data"  # Shared memory name from serial acquisition
NUM_CHANNELS = 4  # Number of ADS1256 channels
DISPLAY_RATE = 10  # Hz - how often to print values


class TorqueSensorReceiver:
    """Manages connection to ADS1256 shared memory and applies calibration"""

    def __init__(self):
        self.shm = None
        self.shm_array = None
        self.num_sensors = NUM_CHANNELS
        self.is_running = True

        # Generate hardware IDs for each channel (since ADS1256 doesn't provide unique IDs)
        self.hardware_ids = [f"ADS1256_CH{i}" for i in range(NUM_CHANNELS)]

        # Calibration data
        self.calibration_slopes = []
        self.calibration_offsets = []
        self.is_calibrated = []

    def connect_to_sensors(self):
        """Connect to ADS1256 shared memory block"""
        print(f"Connecting to ADS1256 shared memory: '{SHM_NAME}'")

        try:
            # Connect to existing shared memory (created by serial_acquisition_and_plot_4ch.py)
            self.shm = shared_memory.SharedMemory(name=SHM_NAME)
            self.shm_array = np.ndarray((NUM_CHANNELS, 2), dtype=np.float64, buffer=self.shm.buf)

            print(f"✓ Successfully connected to shared memory")
            print(f"  Found {NUM_CHANNELS} ADC channels")

            # Display channel names
            channel_names = ['Ch0 (0-1)', 'Ch1 (2-3)', 'Ch2 (4-5)', 'Ch3 (6-7)']
            for i, name in enumerate(channel_names):
                print(f"  [{i}] {name}")

            return True

        except FileNotFoundError:
            print(f"✗ Shared memory block '{SHM_NAME}' not found")
            print(f"  Make sure serial_acquisition_and_plot_4ch.py is running first!")
            return False
        except Exception as e:
            print(f"✗ Error connecting to shared memory: {e}")
            traceback.print_exc()
            return False

    def read_single_sensor_raw(self, sensor_idx):
        """Read raw ADC value from a single channel"""
        if sensor_idx >= self.num_sensors or self.shm_array is None:
            return 0.0

        try:
            # Read directly from shared memory: [timestamp, value]
            value = self.shm_array[sensor_idx, 1]
            return value
        except Exception:
            return 0.0

    def read_torque_sensors(self):
        """Read latest values from all connected sensors and apply calibration"""
        torque_values = np.zeros(self.num_sensors)

        for i in range(self.num_sensors):
            # Read raw ADC value
            raw_value = self.read_single_sensor_raw(i)

            # Apply calibration if available
            if self.is_calibrated[i]:
                # Convert raw ADC value to calibrated torque (N⋅m)
                torque_values[i] = self.calibration_slopes[i] * raw_value + self.calibration_offsets[i]
            else:
                # No calibration, just pass through raw value
                torque_values[i] = raw_value

        return torque_values

    def calibrate_sensors(self, distance_m=None):
        """
        Run interactive calibration for all sensors with automatic save/load.
        Checks for saved calibration per sensor and prompts user to use or recalibrate.

        Args:
            distance_m: Distance from joint to load cell (meters). If None, will prompt or load from saved.
        """
        print("\n" + "="*60)
        print("STARTING SENSOR CALIBRATION")
        print("="*60)

        # Track if we need to prompt for distance (only if at least one sensor needs calibration)
        distance_needed = False

        for i in range(self.num_sensors):
            hw_id = self.hardware_ids[i]
            print(f"\n{'='*60}")
            print(f"Sensor {i} (Hardware ID: {hw_id[:16]}...)")
            print(f"{'='*60}")

            # Try to load saved calibration for this hardware ID
            saved_cal = load_calibration_from_file(hw_id)

            if saved_cal is not None:
                slope, offset, saved_distance, r_squared, cal_date = saved_cal
                print(f"✓ Found saved calibration from {cal_date}")
                print(f"  Equation: τ = {slope:.6e} × ADC + {offset:.6f}")
                print(f"  Distance: {saved_distance:.3f} m")
                print(f"  R² fit: {r_squared:.6f}")

                response = input(f"\nUse this saved calibration? (y/n): ").strip().lower()

                if response in ['y', 'yes']:
                    # Use saved calibration
                    self.calibration_slopes.append(slope)
                    self.calibration_offsets.append(offset)
                    self.is_calibrated.append(True)
                    print(f"  ✓ Loaded saved calibration for sensor {i}")
                    continue
                else:
                    print(f"  → Will recalibrate sensor {i}")
                    distance_needed = True
            else:
                print(f"ℹ No saved calibration found for this sensor")
                print(f"  → Will calibrate sensor {i}")
                distance_needed = True

            # If we reach here, we need to calibrate this sensor
            # Get distance if not already provided
            if distance_m is None and distance_needed:
                distance_m = get_distance_from_user()
                distance_needed = False  # Only ask once

            # Create a lambda to read this specific sensor (capture i with default argument)
            sensor_reader = lambda idx=i: self.read_single_sensor_raw(idx)

            # Run calibration
            slope, offset, r_squared = calibrate_single_sensor(
                sensor_id=i,
                hardware_id=hw_id,
                sensor_reader_func=sensor_reader,
                distance_m=distance_m,
                num_points=5
            )

            # Store calibration results
            if slope is not None and offset is not None:
                self.calibration_slopes.append(slope)
                self.calibration_offsets.append(offset)
                self.is_calibrated.append(True)

                # Save to file automatically
                save_calibration_to_file(hw_id, slope, offset, distance_m, r_squared)
                print(f"  ✓ Calibration saved for hardware ID: {hw_id[:16]}...")
            else:
                self.calibration_slopes.append(1.0)  # Pass-through
                self.calibration_offsets.append(0.0)
                self.is_calibrated.append(False)

        # Summary
        print("\n" + "="*60)
        print("CALIBRATION SUMMARY")
        print("="*60)
        num_calibrated = sum(self.is_calibrated)
        print(f"Sensors calibrated: {num_calibrated}/{self.num_sensors}")

        for i in range(self.num_sensors):
            if self.is_calibrated[i]:
                print(f"  Sensor {i} ({self.hardware_ids[i]}): τ = {self.calibration_slopes[i]:.6e} × ADC + {self.calibration_offsets[i]:.6f}")
            else:
                print(f"  Sensor {i} ({self.hardware_ids[i]}): Uncalibrated (raw ADC)")

        print("="*60 + "\n")

    def cleanup(self):
        """Close shared memory connection"""
        print("\nClosing shared memory connection...")
        if self.shm is not None:
            try:
                self.shm.close()
            except:
                pass


def rate_sleep(rate_hz):
    """Helper function to sleep at a specific rate"""
    period = 1.0 / rate_hz
    return lambda: time.sleep(period)


if __name__ == '__main__':
    print("="*60)
    print("ADS1256 Torque Sensor Calibration and Reader")
    print("="*60)
    print(f"Shared Memory: {SHM_NAME}")
    print(f"Display Rate: {DISPLAY_RATE} Hz")
    print(f"Channels: {NUM_CHANNELS}")
    print("="*60)

    # Create receiver instance
    receiver = TorqueSensorReceiver()

    # Connect to sensors
    if not receiver.connect_to_sensors():
        print("\nExiting due to connection failure.")
        sys.exit(1)

    # Run calibration sequence (will auto-load saved calibrations or prompt)
    receiver.calibrate_sensors()

    # Create rate limiter
    rate = rate_sleep(DISPLAY_RATE)

    # Statistics
    sample_count = 0
    start_time = time.time()
    last_print_time = start_time

    # Capture Ctrl+C signal
    signal.signal(signal.SIGINT, signal.default_int_handler)

    print(f"\n{'='*60}")
    print("Reading calibrated torque sensor data...")
    print(f"Press Ctrl+C to stop")
    print(f"{'='*60}\n")

    try:
        while True:
            # Read torque sensor values
            torque_values = receiver.read_torque_sensors()

            # Update statistics
            sample_count += 1
            current_time = time.time()

            # Print status at display rate
            elapsed = current_time - start_time
            print(f"[{elapsed:.1f}s] Sample {sample_count} | Torques (N⋅m): {torque_values}")

            # Sleep to maintain rate
            rate()

    except KeyboardInterrupt:
        print("\n\n" + "="*60)
        print("Shutting down...")
        print("="*60)

    except Exception as e:
        print(f"\n✗ Error in main loop: {e}")
        traceback.print_exc()

    finally:
        # Cleanup
        receiver.cleanup()

        # Print final statistics
        elapsed = time.time() - start_time
        if elapsed > 0:
            avg_rate = sample_count / elapsed
            print(f"\nTotal samples: {sample_count}")
            print(f"Total time: {elapsed:.2f}s")
            print(f"Average rate: {avg_rate:.1f} Hz")

        print("\nGoodbye!")
