"""
Torque Sensor Calibration Module

Provides interactive calibration routines for converting load cell readings (mV)
to calibrated torque values (N⋅m).

Author: Jared Grinberg
"""

import numpy as np
import time
import os

# Default calibration file location (in same directory as this script)
_DRIVER_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_CALIBRATION_FILE = os.path.join(_DRIVER_DIR, "torque_sensor_calibration.json")


def calibrate_single_sensor(sensor_id, hardware_id, sensor_reader_func, distance_m, num_points=5):
    """
    Interactive calibration for a single torque sensor.

    Args:
        sensor_id: Index of the sensor (0, 1, etc.)
        hardware_id: Hardware unique ID string
        sensor_reader_func: Function that returns current mV reading
        distance_m: Distance from joint to load cell (meters)
        num_points: Number of calibration points to collect (default: 5)

    Returns:
        (slope, offset): Linear calibration coefficients where torque = slope * mV + offset
        Returns (None, None) if calibration is skipped or fails
    """

    print(f"\n{'='*60}")
    print(f"Sensor {sensor_id} (Hardware ID: {hardware_id[:16]}...)")
    print(f"{'='*60}")

    # Ask if user wants to calibrate this sensor
    response = input(f"Do you want to calibrate this sensor? (y/n): ").strip().lower()

    if response not in ['y', 'yes']:
        print(f"⚠ Skipping calibration for sensor {sensor_id}")
        print(f"  (Will use uncalibrated raw mV values)")
        return None, None, None

    print(f"\nCalibration sequence: {num_points} measurement points")
    print(f"Distance from joint: {distance_m:.3f} meters")
    print(f"\nSuggested weights: 0g, 100g, 250g, 500g, 1000g")
    print(f"(You can use any weights, just enter the actual mass)\n")

    # Storage for calibration data
    measured_mV = []
    calculated_torque = []

    # Collect calibration points
    for point_num in range(1, num_points + 1):
        print(f"--- Point {point_num}/{num_points} ---")

        # Get weight from user
        while True:
            try:
                weight_g = float(input(f"Enter weight in grams (0 for no weight): "))
                if weight_g < 0:
                    print("  ✗ Weight cannot be negative. Try again.")
                    continue
                break
            except ValueError:
                print("  ✗ Invalid input. Please enter a number.")

        # Wait a moment for sensor to settle
        print(f"  Stabilizing sensor...", end='', flush=True)
        time.sleep(0.5)
        print(" ready")

        # Read sensor multiple times and average
        NUM_SAMPLES = 20
        samples = []
        for _ in range(NUM_SAMPLES):
            samples.append(sensor_reader_func())
            time.sleep(0.01)

        avg_mV = np.mean(samples)
        std_mV = np.std(samples)

        # Convert weight to torque
        force_N = (weight_g / 1000.0) * 9.81  # Convert grams to Newtons
        torque_Nm = force_N * distance_m      # Torque = Force × Distance

        # Store data point
        measured_mV.append(avg_mV)
        calculated_torque.append(torque_Nm)

        print(f"  ✓ Measured: {avg_mV:.4f} mV (±{std_mV:.4f})")
        print(f"  ✓ Torque: {torque_Nm:.6f} N⋅m\n")

    # Perform linear regression
    print("Performing linear fit...", end='', flush=True)

    # Convert to numpy arrays
    mV_array = np.array(measured_mV)
    torque_array = np.array(calculated_torque)

    # Linear fit: torque = slope * mV + offset
    # Using numpy polyfit (degree 1 = linear)
    coefficients = np.polyfit(mV_array, torque_array, deg=1)
    slope = coefficients[0]
    offset = coefficients[1]

    # Calculate R² (goodness of fit)
    torque_predicted = slope * mV_array + offset
    ss_res = np.sum((torque_array - torque_predicted) ** 2)
    ss_tot = np.sum((torque_array - np.mean(torque_array)) ** 2)

    if ss_tot > 0:
        r_squared = 1 - (ss_res / ss_tot)
    else:
        r_squared = 0.0

    print(" done!\n")

    # Display results
    print(f"{'='*60}")
    print(f"✓ Calibration Complete for Sensor {sensor_id}")
    print(f"{'='*60}")
    print(f"Equation: Torque (N⋅m) = {slope:.6f} × mV + {offset:.6f}")
    print(f"R² (fit quality): {r_squared:.6f}")

    if r_squared < 0.95:
        print(f"⚠ Warning: Low R² value. Check sensor readings and weights.")

    print(f"{'='*60}\n")

    return slope, offset, r_squared


def get_distance_from_user():
    """
    Prompt user for distance from joint to load cell.

    Returns:
        distance_m: Distance in meters
    """
    print("\n" + "="*60)
    print("TORQUE SENSOR CALIBRATION SETUP")
    print("="*60)
    print("\nTorque is calculated as: τ = F × r")
    print("Where:")
    print("  F = Force from load cell (Newtons)")
    print("  r = Distance from joint center to load cell (meters)")
    print("  τ = Resulting torque (Newton-meters)\n")

    while True:
        try:
            distance_m = float(input("Enter distance from joint to load cell (in meters): "))
            if distance_m <= 0:
                print("  ✗ Distance must be positive. Try again.")
                continue

            # Confirm with user
            distance_mm = distance_m * 1000
            print(f"\n  Distance: {distance_m:.3f} m ({distance_mm:.1f} mm)")
            confirm = input("  Is this correct? (y/n): ").strip().lower()

            if confirm in ['y', 'yes']:
                return distance_m
            else:
                print("  Let's try again.\n")

        except ValueError:
            print("  ✗ Invalid input. Please enter a number (e.g., 0.15 for 15cm).")


def save_calibration_to_file(hardware_id, slope, offset, distance_m, r_squared, filename=_DEFAULT_CALIBRATION_FILE):
    """
    Save calibration data for a specific sensor (identified by hardware ID) to JSON file.
    Appends/updates the calibration database keyed by hardware ID.

    Args:
        hardware_id: Unique hardware ID string from Arduino
        slope: Calibration slope coefficient
        offset: Calibration offset coefficient
        distance_m: Distance from joint to load cell (meters)
        r_squared: Goodness of fit metric
        filename: Path to calibration file
    """
    import json
    import os
    from datetime import datetime

    # Load existing calibrations or create new dict
    if os.path.exists(filename):
        with open(filename, 'r') as f:
            calibration_db = json.load(f)
    else:
        calibration_db = {"calibrations": {}}

    # Add/update this sensor's calibration
    calibration_db["calibrations"][hardware_id] = {
        "slope": slope,
        "offset": offset,
        "distance_m": distance_m,
        "r_squared": r_squared,
        "calibration_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    # Write back to file
    with open(filename, 'w') as f:
        json.dump(calibration_db, f, indent=2)


def load_calibration_from_file(hardware_id, filename=_DEFAULT_CALIBRATION_FILE):
    """
    Load calibration data for a specific sensor (identified by hardware ID).

    Args:
        hardware_id: Unique hardware ID string from Arduino
        filename: Path to calibration file

    Returns:
        (slope, offset, distance_m, r_squared, calibration_date): Calibration data tuple
        or None if not found
    """
    import json
    import os

    if not os.path.exists(filename):
        return None

    try:
        with open(filename, 'r') as f:
            calibration_db = json.load(f)

        if hardware_id in calibration_db.get("calibrations", {}):
            cal = calibration_db["calibrations"][hardware_id]
            return (
                cal["slope"],
                cal["offset"],
                cal["distance_m"],
                cal["r_squared"],
                cal["calibration_date"]
            )
        else:
            return None

    except (json.JSONDecodeError, KeyError) as e:
        print(f"⚠ Warning: Error reading calibration file: {e}")
        return None
