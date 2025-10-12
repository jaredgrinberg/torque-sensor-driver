"""
Torque Sensor Receiver with Arduino Handshake

Discovers Arduino Due devices, performs hardware ID handshaking,
and reads torque sensor data into shared memory ring buffers.

Author: Jared Grinberg
"""

import struct
import serial
import time
import threading
import numpy as np
from multiprocessing import shared_memory

# Configuration parameters
BAUD_RATE = 2000000
POINTS_TO_AVERAGE = 100   # Number of points to average together

# Shared memory configuration
SHARED_MEMORY_NAME_PREFIX = "torque_sensor_data"
BUFFER_SIZE = 10000  # Number of (timestamp, value) pairs to store

# Registry file path (same directory as this script)
import os as _os
SCRIPT_DIR = _os.path.dirname(_os.path.abspath(__file__))
REGISTRY_FILE = _os.path.join(SCRIPT_DIR, "torque_sensors_registry.txt")

# Frame format constants
START_MARKER = 0xAA
END_MARKER = 0x55
FRAME_SIZE = 11  # 1 start + 4 timestamp + 4 data + 1 checksum + 1 end


def perform_handshake(serial_port, baud_rate):
    """
    Perform handshake with Arduino to get hardware ID
    Returns: (serial_connection, hardware_id) or (None, None) if failed
    """
    print(f"Opening port: {serial_port}")
    
    try:
        ser = serial.Serial(serial_port, baud_rate, timeout=5)
        time.sleep(2.5)  # Wait for Arduino reset
        
        print("Waiting for UNIQUE_ID...")
        
        # Read UNIQUE_ID line
        unique_id = None
        attempts = 0
        while attempts < 10:
            if ser.in_waiting:
                line = ser.readline().decode('ascii', errors='ignore').strip()
                print(f"  Received: {line}")
                
                if line.startswith('UNIQUE_ID:'):
                    unique_id = line.split(':')[1]
                    print(f"  ✓ Got hardware ID: {unique_id}")
                    break
            
            time.sleep(0.1)
            attempts += 1
        
        if unique_id is None:
            print("  ✗ Failed to receive UNIQUE_ID")
            ser.close()
            return None, None
        
        # Send acknowledgment
        print("Sending ACK...")
        ser.write(b'ACK\n')
        time.sleep(0.1)
        
        # Wait for READY confirmation
        ready = ser.readline().decode('ascii', errors='ignore').strip()
        print(f"  Received: {ready}")
        
        if ready == "READY":
            print("  ✓ Handshake complete!")
            return ser, unique_id
        else:
            print("  ✗ Handshake failed")
            ser.close()
            return None, None
            
    except Exception as e:
        print(f"  ✗ Handshake error: {e}")
        return None, None

class SerialReader(threading.Thread):
    def __init__(self, serial_conn, hardware_id, shared_mem):
        super().__init__()
        self.serial_conn = serial_conn  # Already connected!
        self.hardware_id = hardware_id
        self.shared_mem = shared_mem
        self.running = True
        # Buffer for averaging
        self.value_buffer = []
        self.timestamp_buffer = []

        # Create numpy array view of shared memory
        # Format: [write_index, read_index, buffer_size, data pairs...]
        self.buffer = np.ndarray((3 + BUFFER_SIZE * 2,), dtype=np.float64, buffer=self.shared_mem.buf)
        self.buffer[0] = 0  # write_index
        self.buffer[1] = 0  # read_index
        self.buffer[2] = BUFFER_SIZE  # buffer_size

    def find_start_marker(self, buffer):
        for i in range(len(buffer) - FRAME_SIZE + 1):
            if buffer[i] == START_MARKER:
                return i
        return -1

    def verify_checksum(self, timestamp_bytes, data_bytes, received_checksum):
        calculated_checksum = sum(timestamp_bytes) + sum(data_bytes)
        calculated_checksum = calculated_checksum & 0xFF
        return calculated_checksum == received_checksum

    def process_averaged_data(self):
        if len(self.value_buffer) >= POINTS_TO_AVERAGE:
            # Calculate average value
            avg_value = np.mean(self.value_buffer)
            # Use the last timestamp from the buffer
            avg_timestamp = self.timestamp_buffer[-1]

            # Write to shared memory (ring buffer)
            write_idx = int(self.buffer[0])
            buffer_size = int(self.buffer[2])

            # Write timestamp and value at current position
            self.buffer[3 + write_idx * 2] = avg_timestamp
            self.buffer[3 + write_idx * 2 + 1] = avg_value

            # Update write index (circular)
            self.buffer[0] = (write_idx + 1) % buffer_size

            # Clear buffers
            self.value_buffer = []
            self.timestamp_buffer = []

    def run(self):
        # Serial connection already opened during handshake
        print(f"Starting data reader for sensor {self.hardware_id}")
        
        buffer = bytearray()
        while self.running:
            try:
                if self.serial_conn.in_waiting:
                    buffer.extend(self.serial_conn.read(self.serial_conn.in_waiting))

                while len(buffer) >= FRAME_SIZE:
                    start_pos = self.find_start_marker(buffer)
                    
                    if start_pos == -1:
                        if len(buffer) > FRAME_SIZE:
                            buffer = buffer[-(FRAME_SIZE-1):]
                        break

                    if start_pos > 0:
                        buffer = buffer[start_pos:]
                        
                    if len(buffer) < FRAME_SIZE:
                        break

                    if buffer[FRAME_SIZE-1] != END_MARKER:
                        buffer = buffer[1:]
                        continue

                    timestamp_bytes = buffer[1:5]
                    data_bytes = buffer[5:9]
                    checksum = buffer[9]

                    if not self.verify_checksum(timestamp_bytes, data_bytes, checksum):
                        print("Checksum error")
                        buffer = buffer[1:]
                        continue

                    try:
                        timestamp = struct.unpack('<L', timestamp_bytes)[0]
                        value = struct.unpack('<l', data_bytes)[0]
                        
                        # Add to averaging buffers
                        self.value_buffer.append(value)
                        self.timestamp_buffer.append(timestamp)
                        
                        # Process averaged data if we have enough points
                        self.process_averaged_data()
                        
                    except struct.error as e:
                        print(f"Error unpacking data: {e}")
                    
                    buffer = buffer[FRAME_SIZE:]
                
                else:
                    self.serial_conn.timeout = 0.001
                    self.serial_conn.read(1)

            except serial.SerialException as e:
                print(f"Serial exception: {e}")
                break

    def stop(self):
        self.running = False
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()
            print("Serial connection closed.")

if __name__ == "__main__":
    import sys
    import os
    import serial.tools.list_ports

    # ===== FIND ALL ARDUINO PORTS =====
    print("="*70)
    print("  Searching for Arduino Due devices...")
    print("="*70)

    ports = serial.tools.list_ports.comports()

    arduino_ports = []
    for port in ports:
        if port.vid == 0x2341 and port.pid == 0x003e:  # Arduino Due Native Port
            arduino_ports.append(port.device)

    if len(arduino_ports) == 0:
        print("✗ No Arduino Due Native Ports found")
        print("\nMake sure:")
        print("  1. Arduino is plugged into Native USB port")
        print("  2. Arduino is powered on")
        sys.exit(1)

    print(f"Found {len(arduino_ports)} Arduino Due Native Port(s):")
    for i, port in enumerate(arduino_ports):
        print(f"  [{i}] {port}")

    # ===== HANDSHAKE AND SETUP ALL ARDUINOS =====
    serial_readers = []
    shared_memories = []
    registry_entries = []
    sensor_index = 0

    for port in arduino_ports:
        print("\n" + "="*70)
        print(f"  Performing handshake with {port}...")
        print("="*70)

        serial_conn, hw_id = perform_handshake(port, BAUD_RATE)

        if serial_conn is None:
            print(f"\n✗ Handshake failed for {port}. Skipping.")
            continue

        print(f"\n✓ Connected to sensor: {hw_id}")

        # Create shared memory for this sensor with simple name
        shm_name = f"{SHARED_MEMORY_NAME_PREFIX}_{sensor_index}"
        shm_size = (3 + BUFFER_SIZE * 2) * 8  # 8 bytes per float64
        print(f"Creating shared memory '{shm_name}' ({shm_size} bytes)...")

        try:
            # Try to unlink any existing shared memory first
            try:
                existing_shm = shared_memory.SharedMemory(name=shm_name)
                existing_shm.close()
                existing_shm.unlink()
                print("  Cleaned up existing shared memory")
            except FileNotFoundError:
                pass

            shm = shared_memory.SharedMemory(name=shm_name, create=True, size=shm_size)
            print(f"✓ Shared memory created")
        except Exception as e:
            print(f"✗ Failed to create shared memory: {e}")
            serial_conn.close()
            continue

        # Start the serial reader thread for this sensor
        serial_reader = SerialReader(serial_conn, hw_id, shm)
        serial_reader.start()

        serial_readers.append(serial_reader)
        shared_memories.append((shm, shm_name))
        # Store mapping: shm_name,hw_id
        registry_entries.append(f"{shm_name},{hw_id}")

        print(f"✓ Serial reader started for {hw_id} → {shm_name}")
        sensor_index += 1

    if len(serial_readers) == 0:
        print("\n✗ No sensors successfully initialized. Exiting.")
        sys.exit(1)

    # Write registry file with all sensor shared memory names
    with open(REGISTRY_FILE, 'w') as f:
        for entry in registry_entries:
            f.write(entry + '\n')
    print(f"\n✓ Registry file created: {REGISTRY_FILE}")

    print("\n" + "="*70)
    print(f"  Running {len(serial_readers)} serial reader(s)")
    print("="*70)
    for shm, shm_name in shared_memories:
        print(f"  • {shm_name}")
    print("\nPress Ctrl+C to stop...")

    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n\nStopping all readers...")
        for serial_reader in serial_readers:
            serial_reader.stop()

        for serial_reader in serial_readers:
            serial_reader.join()

        print("Cleaning up shared memories...")
        for shm, shm_name in shared_memories:
            shm.close()
            shm.unlink()

        # Remove registry file
        if os.path.exists(REGISTRY_FILE):
            os.remove(REGISTRY_FILE)
            print(f"✓ Registry file removed")

        print("✓ All readers stopped and cleaned up")
