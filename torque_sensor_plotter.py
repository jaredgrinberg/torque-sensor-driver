"""
Torque Sensor Real-Time Plotter

PyQt5-based GUI application for real-time visualization of torque sensor data
from shared memory.

Author: Jared Grinberg
"""

import sys
import os
import numpy as np
from collections import deque
from multiprocessing import shared_memory
from PyQt5 import QtWidgets, QtGui
import pyqtgraph as pg

# Shared memory configuration (must match the receiver)
SHARED_MEMORY_NAME_PREFIX = "torque_sensor_data"
BUFFER_SIZE = 10000
DATA_POINTS = 10000  # Number of points to display on plot
POINTS_TO_AVERAGE = 100  # Must match receiver setting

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

class PlotWindow(QtWidgets.QMainWindow):
    def __init__(self, available_sensors):
        super().__init__()
        self.setWindowTitle(f"Torque Sensor Data Plot (Averaged over {POINTS_TO_AVERAGE} points)")
        self.available_sensors = available_sensors
        self.current_sensor = None
        self.shared_mem = None
        self.buffer = None
        self.timestamps = deque(maxlen=DATA_POINTS)
        self.values = deque(maxlen=DATA_POINTS)
        self.start_time = None
        self.last_read_idx = 0

        # Create main widget and layout
        main_widget = QtWidgets.QWidget()
        self.setCentralWidget(main_widget)
        layout = QtWidgets.QVBoxLayout(main_widget)

        # Sensor selection dropdown
        sensor_layout = QtWidgets.QHBoxLayout()
        sensor_layout.addWidget(QtWidgets.QLabel("Select Sensor:"))
        self.sensor_combo = QtWidgets.QComboBox()
        for shm_name, hw_id in available_sensors:
            # Display both sensor number and hardware ID
            sensor_num = shm_name.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")
            display_name = f"Sensor {sensor_num} ({hw_id})"
            self.sensor_combo.addItem(display_name, shm_name)  # Display name, user data = shm name
        self.sensor_combo.currentIndexChanged.connect(self.on_sensor_changed)
        sensor_layout.addWidget(self.sensor_combo)
        layout.addLayout(sensor_layout)

        # Set up the plot
        self.plot_widget = pg.PlotWidget()
        layout.addWidget(self.plot_widget)
        self.plot_widget.setLabel('left', f'ADC Value (Averaged over {POINTS_TO_AVERAGE} points)')
        self.plot_widget.setLabel('bottom', 'Time (ms)')
        self.plot_widget.showGrid(x=True, y=True)
        self.plot_data = self.plot_widget.plot(pen=pg.mkPen('y', width=2))

        # Add statistics label
        self.stats_label = QtWidgets.QLabel()
        layout.addWidget(self.stats_label)

        # Create button layout
        button_layout = QtWidgets.QHBoxLayout()

        # Clear button
        self.clear_button = QtWidgets.QPushButton("Clear Plot")
        self.clear_button.clicked.connect(self.clear_plot)
        button_layout.addWidget(self.clear_button)

        # Add button layout to main layout
        layout.addLayout(button_layout)

        # Set up a timer to update the plot
        self.timer = pg.QtCore.QTimer()
        self.timer.timeout.connect(self.update_plot)
        self.timer.start(50)  # 20 FPS

        # Connect to the first sensor by default
        if len(available_sensors) > 0:
            self.connect_to_sensor(available_sensors[0][0])  # First element is shm_name

    def connect_to_sensor(self, shm_name):
        """Connect to a specific sensor's shared memory"""
        # Close existing connection if any
        if self.shared_mem is not None:
            self.shared_mem.close()

        # Clear existing data
        self.timestamps.clear()
        self.values.clear()
        self.start_time = None
        self.last_read_idx = 0
        self.plot_data.setData([], [])

        try:
            self.shared_mem = shared_memory.SharedMemory(name=shm_name, create=False)
            self.buffer = np.ndarray((3 + BUFFER_SIZE * 2,), dtype=np.float64, buffer=self.shared_mem.buf)
            self.current_sensor = shm_name
            sensor_num = shm_name.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")
            self.setWindowTitle(f"Sensor {sensor_num} (Averaged over {POINTS_TO_AVERAGE} points)")
            print(f"✓ Connected to sensor: {shm_name}")
        except Exception as e:
            print(f"✗ Failed to connect to {shm_name}: {e}")
            self.shared_mem = None
            self.buffer = None

    def on_sensor_changed(self, index):
        """Handle sensor selection change"""
        if index >= 0:
            shm_name = self.sensor_combo.itemData(index)
            self.connect_to_sensor(shm_name)

    def clear_plot(self):
        """Clear all data from the plot"""
        self.timestamps.clear()
        self.values.clear()
        self.start_time = None
        self.plot_data.setData([], [])
        self.stats_label.setText("Plot cleared")

    def update_plot(self):
        # Skip if not connected to a sensor
        if self.buffer is None:
            return

        # Read new data from shared memory
        write_idx = int(self.buffer[0])
        buffer_size = int(self.buffer[2])

        new_data = False

        # Read all new data points since last read
        while self.last_read_idx != write_idx:
            # Read timestamp and value
            timestamp = self.buffer[3 + self.last_read_idx * 2]
            value = self.buffer[3 + self.last_read_idx * 2 + 1]

            if self.start_time is None:
                self.start_time = timestamp

            relative_time = timestamp - self.start_time

            self.timestamps.append(relative_time)
            self.values.append(value)

            # Move to next position (circular)
            self.last_read_idx = (self.last_read_idx + 1) % buffer_size
            new_data = True

        if new_data and self.values:
            self.plot_data.setData(x=np.array(self.timestamps), y=np.array(self.values))

            values_array = np.array(self.values)
            stats_text = (
                f"Mean: {np.mean(values_array):.1f} | "
                f"Std: {np.std(values_array):.1f} | "
                f"Min: {np.min(values_array):.1f} | "
                f"Max: {np.max(values_array):.1f} | "
                f"Points: {len(self.values)}"
            )
            self.stats_label.setText(stats_text)

    def closeEvent(self, event):
        """Clean up when window closes"""
        if self.shared_mem is not None:
            self.shared_mem.close()
        event.accept()

if __name__ == "__main__":
    # Set up dark theme
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle('Fusion')
    palette = QtGui.QPalette()
    palette.setColor(QtGui.QPalette.Window, QtGui.QColor(53, 53, 53))
    palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor(255, 255, 255))
    palette.setColor(QtGui.QPalette.Base, QtGui.QColor(25, 25, 25))
    palette.setColor(QtGui.QPalette.AlternateBase, QtGui.QColor(53, 53, 53))
    palette.setColor(QtGui.QPalette.Text, QtGui.QColor(255, 255, 255))
    palette.setColor(QtGui.QPalette.Button, QtGui.QColor(53, 53, 53))
    palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor(255, 255, 255))
    app.setPalette(palette)

    # Find available sensors
    print("Scanning for available sensors...")
    available_sensors = find_available_sensors()

    if len(available_sensors) == 0:
        print(f"✗ No sensors found")
        print(f"\nMake sure the serial receiver is running first!")
        print(f"Looking for registry file: {REGISTRY_FILE}")
        sys.exit(1)

    print(f"✓ Found {len(available_sensors)} sensor(s):")
    for shm_name, hw_id in available_sensors:
        sensor_num = shm_name.replace(f"{SHARED_MEMORY_NAME_PREFIX}_", "")
        print(f"  • Sensor {sensor_num}: {hw_id}")

    # Start the Qt application
    window = PlotWindow(available_sensors)
    window.resize(800, 600)
    window.show()

    print("\nPlotter running. Use dropdown to select sensor. Close window to exit.")

    ret = app.exec_()
    sys.exit(ret)
