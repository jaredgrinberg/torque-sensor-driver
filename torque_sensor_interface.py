"""
Torque Sensor Interface for ARC Bridge

LCM interface layer that reads torque sensor data from shared memory,
applies calibration, and publishes via LCM for integration with ARC Bridge.

Author: Jared Grinberg
"""

import os
import sys
import signal
import time
import traceback
import numpy as np
from threading import Thread
from multiprocessing import shared_memory

# Add the parent directory to the path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import lcm
from lcm_types.robot_lcm import arm2dof_state_t
from calibration import calibrate_single_sensor, get_distance_from_user, load_calibration_from_file, save_calibration_to_file

# Configuration
TOPIC_TORQUE_SENSORS = "torque_sensors"
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_FILE = os.path.join(SCRIPT_DIR, "torque_sensors_registry.txt")
BUFFER_SIZE = 10000
PUBLISH_RATE = 1000  # Hz


class TorqueSensorReceiver:
    """Manages connection to shared memory torque sensors"""

    def __init__(self):
        self.shared_memories = []
        self.sensor_buffers = []
        self.hardware_ids = []
        self.num_sensors = 0
        self.is_running = True

        # Calibration data
        self.calibration_slopes = []
        self.calibration_offsets = []
        self.is_calibrated = []

    def connect_to_sensors(self):
        """Read registry file and connect to shared memory blocks"""
        if not os.path.exists(REGISTRY_FILE):
            print(f"✗ Registry file not found: {REGISTRY_FILE}")
            print("  Make sure torque_sensor_receiver is running first!")
            return False

        print(f"Reading torque sensor registry: {REGISTRY_FILE}")

        try:
            with open(REGISTRY_FILE, 'r') as f:
                entries = f.readlines()

            print(f"Found {len(entries)} torque sensor(s) in registry")

            for i, entry in enumerate(entries):
                entry = entry.strip()
                if not entry:
                    continue

                parts = entry.split(',')
                if len(parts) != 2:
                    print(f"  ✗ Invalid registry entry: {entry}")
                    continue

                shm_name, hw_id = parts
                print(f"  [{i}] Connecting to sensor: {hw_id[:16]}... → {shm_name}")

                try:
                    shm = shared_memory.SharedMemory(name=shm_name)
                    buffer = np.ndarray((3 + BUFFER_SIZE * 2,), dtype=np.float64, buffer=shm.buf)

                    self.shared_memories.append(shm)
                    self.sensor_buffers.append(buffer)
                    self.hardware_ids.append(hw_id)

                    print(f"      ✓ Connected")

                except FileNotFoundError:
                    print(f"      ✗ Shared memory block not found: {shm_name}")
                    continue
                except Exception as e:
                    print(f"      ✗ Error: {e}")
                    continue

            self.num_sensors = len(self.sensor_buffers)

            if self.num_sensors > 0:
                print(f"\n✓ Successfully connected to {self.num_sensors} torque sensor(s)")
                return True
            else:
                print(f"\n✗ Failed to connect to any torque sensors")
                return False

        except Exception as e:
            print(f"✗ Error reading registry: {e}")
            traceback.print_exc()
            return False

    def read_single_sensor_raw(self, sensor_idx):
        """Read raw mV value from a single sensor"""
        if sensor_idx >= self.num_sensors:
            return 0.0

        buffer = self.sensor_buffers[sensor_idx]
        write_idx = int(buffer[0])
        buffer_size = int(buffer[2])

        if write_idx > 0:
            idx = (write_idx - 1) % buffer_size
            value = buffer[3 + idx * 2 + 1]
            return value

        return 0.0

    def read_torque_sensors(self):
        """Read latest values from all connected sensors and apply calibration"""
        torque_values = np.zeros(self.num_sensors)

        for i in range(self.num_sensors):
            # Read raw mV value
            raw_mV = self.read_single_sensor_raw(i)

            # Apply calibration if available
            if self.is_calibrated[i]:
                # Convert mV to calibrated torque (N⋅m)
                torque_values[i] = self.calibration_slopes[i] * raw_mV + self.calibration_offsets[i]
            else:
                # No calibration, just pass through raw value
                torque_values[i] = raw_mV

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
                print(f"  Equation: τ = {slope:.6f} × mV + {offset:.6f}")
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
                print(f"  Sensor {i} ({self.hardware_ids[i][:16]}...): τ = {self.calibration_slopes[i]:.6f} × mV + {self.calibration_offsets[i]:.6f}")
            else:
                print(f"  Sensor {i} ({self.hardware_ids[i][:16]}...): Uncalibrated (raw mV)")

        print("="*60 + "\n")

    def cleanup(self):
        """Close all shared memory connections"""
        print("\nClosing shared memory connections...")
        for shm in self.shared_memories:
            try:
                shm.close()
            except:
                pass


def rate_sleep(rate_hz):
    """Helper function to sleep at a specific rate"""
    period = 1.0 / rate_hz
    return lambda: time.sleep(period)


if __name__ == '__main__':
    print("="*60)
    print("Torque Sensor Interface for ARC Bridge")
    print("="*60)
    print(f"LCM Topic: {TOPIC_TORQUE_SENSORS}")
    print(f"Publish Rate: {PUBLISH_RATE} Hz")
    print("="*60)

    # Create receiver instance
    receiver = TorqueSensorReceiver()

    # Connect to sensors
    if not receiver.connect_to_sensors():
        print("\nExiting due to connection failure.")
        sys.exit(1)

    # Run calibration sequence (will auto-load saved calibrations or prompt)
    receiver.calibrate_sensors()

    # Initialize LCM
    print(f"\nInitializing LCM...")
    lc = lcm.LCM()
    print(f"✓ LCM initialized")

    # Create rate limiter
    rate = rate_sleep(PUBLISH_RATE)

    # Statistics
    msg_count = 0
    start_time = time.time()
    last_print_time = start_time

    # Capture Ctrl+C signal
    signal.signal(signal.SIGINT, signal.default_int_handler)

    print(f"\n{'='*60}")
    print("Publishing torque sensor data via LCM...")
    print(f"Press Ctrl+C to stop")
    print(f"{'='*60}\n")

    try:
        while True:
            # Read torque sensor values
            torque_values = receiver.read_torque_sensors()

            # Create LCM message
            msg = arm2dof_state_t()
            msg.timestamp = time.time_ns()

            # Only populate torque sensor field (rest will be filled by bridge)
            msg.torque_sensor = torque_values.tolist()

            # Publish to LCM
            lc.publish(TOPIC_TORQUE_SENSORS, msg.encode())

            # Update statistics
            msg_count += 1
            current_time = time.time()

            # Print status every 2 seconds
            if current_time - last_print_time >= 2.0:
                elapsed = current_time - start_time
                actual_rate = msg_count / elapsed
                print(f"[{elapsed:.1f}s] Published {msg_count} messages | "
                      f"Rate: {actual_rate:.1f} Hz | "
                      f"Latest: {torque_values}")
                last_print_time = current_time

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
            avg_rate = msg_count / elapsed
            print(f"\nTotal messages: {msg_count}")
            print(f"Total time: {elapsed:.2f}s")
            print(f"Average rate: {avg_rate:.1f} Hz")

        print("\nGoodbye!")
