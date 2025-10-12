"""
Torque Sensor Data Logger

Logs torque sensor data from shared memory to CSV files for offline analysis.

Author: Jared Grinberg
"""

import sys
import os
import numpy as np
import time
from datetime import datetime
from multiprocessing import shared_memory

# Shared memory configuration (must match the receiver)
SHARED_MEMORY_NAME_PREFIX = "torque_sensor_data"
BUFFER_SIZE = 10000

# Registry file path (same directory as this script)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REGISTRY_FILE = os.path.join(SCRIPT_DIR, "torque_sensors_registry.txt")

def find_available_sensors():
    """Find all available sensors from registry file
    Returns list of tuples: (shm_name, hw_id)
    """
    sensors = []
    if os.path.exists(REGISTRY_FILE):
        with open(REGISTRY_FILE, 'r') as f:
            for line in f:
                line = line.strip()
                if line and ',' in line:
                    shm_name, hw_id = line.split(',', 1)
                    sensors.append((shm_name, hw_id))
    return sensors

class DataLogger:
    def __init__(self, shared_mem, log_filename):
        self.shared_mem = shared_mem
        self.log_filename = log_filename
        self.running = True
        self.last_read_idx = 0
        self.points_logged = 0

        # Create numpy array view of shared memory
        # Format: [write_index, read_index, buffer_size, data pairs...]
        self.buffer = np.ndarray((3 + BUFFER_SIZE * 2,), dtype=np.float64, buffer=self.shared_mem.buf)

        # Open file and write header
        self.file = open(self.log_filename, 'w')
        self.file.write("timestamp_ms,value\n")
        self.file.flush()

    def run(self):
        """Read from shared memory and log to file"""
        print(f"Logging data to: {self.log_filename}")
        print("Press Ctrl+C to stop...\n")

        try:
            while self.running:
                # Read new data from shared memory
                write_idx = int(self.buffer[0])
                buffer_size = int(self.buffer[2])

                # Read all new data points since last read
                while self.last_read_idx != write_idx:
                    # Read timestamp and value
                    timestamp = self.buffer[3 + self.last_read_idx * 2]
                    value = self.buffer[3 + self.last_read_idx * 2 + 1]

                    # Write to file
                    self.file.write(f"{timestamp},{value}\n")
                    self.points_logged += 1

                    # Move to next position (circular)
                    self.last_read_idx = (self.last_read_idx + 1) % buffer_size

                # Flush every ~100 points for safety
                if self.points_logged % 100 == 0:
                    self.file.flush()

                # Small sleep to avoid hammering CPU
                time.sleep(0.001)

        except KeyboardInterrupt:
            print("\n\nStopping logger...")
        finally:
            self.file.flush()
            self.file.close()
            print(f"✓ Logged {self.points_logged} data points")
            print(f"✓ File saved: {self.log_filename}")

if __name__ == "__main__":
    # Find available sensors
    print("Scanning for available sensors...")
    available_sensors = find_available_sensors()

    if len(available_sensors) == 0:
        print(f"✗ No sensors found")
        print(f"\nMake sure the serial receiver is running first!")
        print(f"Looking for registry file: {REGISTRY_FILE}")
        sys.exit(1)

    print(f"✓ Found {len(available_sensors)} sensor(s):")
    for i, (shm_name, hw_id) in enumerate(available_sensors):
        sensor_num = shm_name.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")
        print(f"  [{i}] Sensor {sensor_num}: {hw_id}")

    # Select sensor to log
    selected_shm = None
    selected_hw_id = None
    if len(available_sensors) == 1:
        selected_shm, selected_hw_id = available_sensors[0]
        sensor_num = selected_shm.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")
        print(f"\nLogging Sensor {sensor_num}: {selected_hw_id}")
    else:
        print(f"\nSelect sensor to log:")
        try:
            selection = int(input(f"Enter number (0-{len(available_sensors)-1}): "))
            if 0 <= selection < len(available_sensors):
                selected_shm, selected_hw_id = available_sensors[selection]
            else:
                print("✗ Invalid selection")
                sys.exit(1)
        except ValueError:
            print("✗ Invalid input")
            sys.exit(1)

    sensor_num = selected_shm.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")

    # Generate log filename with timestamp and sensor number
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = f"torque_sensor_log_sensor{sensor_num}_{timestamp}.csv"

    # Attach to existing shared memory
    print(f"\nConnecting to shared memory '{selected_shm}'...")

    try:
        shm = shared_memory.SharedMemory(name=selected_shm, create=False)
        print("✓ Connected to shared memory\n")
    except FileNotFoundError:
        print(f"✗ Shared memory '{selected_shm}' not found")
        print("\nMake sure the serial receiver is running!")
        sys.exit(1)
    except Exception as e:
        print(f"✗ Failed to connect to shared memory: {e}")
        sys.exit(1)

    # Start logging
    logger = DataLogger(shm, log_filename)
    logger.run()

    # Cleanup
    shm.close()  # Don't unlink - receiver owns it
