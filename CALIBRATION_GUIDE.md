# Torque Sensor Calibration Guide

**Author:** Jared Grinberg

## Overview

The torque sensor calibration system converts raw load cell readings (mV) to calibrated torque values (N⋅m) using linear regression. **Calibrations are automatically saved** and tied to each Arduino's unique hardware ID, so they persist across sessions and follow the sensor regardless of USB port.

## How It Works

### Physics:
```
Weight (grams) → Force (Newtons) → Torque (N⋅m)

Force: F = (mass_g / 1000) × 9.81 N
Torque: τ = F × r  (where r = distance from joint)
```

### Calibration:
1. Collect 5 data points: (mV, known_torque)
2. Perform linear fit: `τ = slope × mV + offset`
3. **Automatically save** calibration to `torque_sensor_calibration.json`
4. Apply in real-time: Every mV reading gets converted to torque

### Calibration Persistence:
- Each sensor's calibration is **keyed by hardware ID** (Arduino's unique identifier)
- Calibration survives reboots, USB port changes, and repo moves
- On next startup, automatically detects saved calibrations and prompts to use them

## Running Calibration

### Step 1: Start Receiver
```bash
cd torque_sensor_driver
python torque_sensor_receiver_w_handshake_serial_only.py
```
Leave this running - it writes raw mV to shared memory.

### Step 2: Start Interface (automatic calibration detection)
```bash
cd torque_sensor_driver
python torque_sensor_interface.py
```

The interface automatically checks for saved calibrations and prompts you accordingly.

---

## Calibration Workflows

### **First Time (No Saved Calibration)**

When you run the interface for the first time, you'll see:

```
============================================================
STARTING SENSOR CALIBRATION
============================================================

============================================================
Sensor 0 (Hardware ID: 44203220335053D0...)
============================================================
ℹ No saved calibration found for this sensor
  → Will calibrate sensor 0
```

#### Prompt 1: Distance Setup (only asked once for all sensors)
```
============================================================
TORQUE SENSOR CALIBRATION SETUP
============================================================

Torque is calculated as: τ = F × r
Where:
  F = Force from load cell (Newtons)
  r = Distance from joint center to load cell (meters)
  τ = Resulting torque (Newton-meters)

Enter distance from joint to load cell (in meters): 0.15

  Distance: 0.150 m (150.0 mm)
  Is this correct? (y/n): y
```

#### Prompt 2: Calibration Data Collection
```
Calibration sequence: 5 measurement points
Distance from joint: 0.150 meters

Suggested weights: 0g, 100g, 250g, 500g, 1000g
(You can use any weights, just enter the actual mass)

--- Point 1/5 ---
Enter weight in grams (0 for no weight): 0
  Stabilizing sensor... ready
  ✓ Measured: 2.3456 mV (±0.0012)
  ✓ Torque: 0.000000 N⋅m

--- Point 2/5 ---
Enter weight in grams (0 for no weight): 100
  Stabilizing sensor... ready
  ✓ Measured: 15.6782 mV (±0.0034)
  ✓ Torque: 0.147150 N⋅m

--- Point 3/5 ---
... (continue for 3 more points)

Performing linear fit... done!

============================================================
✓ Calibration Complete for Sensor 0
============================================================
Equation: Torque (N⋅m) = 0.011234 × mV + -0.026341
R² (fit quality): 0.9998
============================================================

  ✓ Calibration saved for hardware ID: 44203220335053D0...
```

If you have multiple sensors, the process repeats for each one (reusing the same distance).

---

### **Subsequent Runs (Saved Calibration Exists)**

When you run the interface again, it automatically detects saved calibrations:

```
============================================================
STARTING SENSOR CALIBRATION
============================================================

============================================================
Sensor 0 (Hardware ID: 44203220335053D0...)
============================================================
✓ Found saved calibration from 2025-10-10 14:32:15
  Equation: τ = 0.011234 × mV + -0.026341
  Distance: 0.150 m
  R² fit: 0.9998

Use this saved calibration? (y/n): y
  ✓ Loaded saved calibration for sensor 0
```

**If you answer 'y':** Calibration is loaded instantly, no data collection needed.

**If you answer 'n':** The interface runs a new calibration sequence and overwrites the saved calibration for that sensor.

---

### **Mixed Scenario (Some Sensors Saved, Some New)**

If you plug in a new Arduino alongside an already-calibrated one:

```
============================================================
Sensor 0 (Hardware ID: 44203220335053D0...)
============================================================
✓ Found saved calibration from 2025-10-10 14:32:15
  Equation: τ = 0.011234 × mV + -0.026341
  Distance: 0.150 m
  R² fit: 0.9998

Use this saved calibration? (y/n): y
  ✓ Loaded saved calibration for sensor 0

============================================================
Sensor 1 (Hardware ID: 5520332035053D1A...)
============================================================
ℹ No saved calibration found for this sensor
  → Will calibrate sensor 1

[Prompts for distance and runs calibration for sensor 1 only]
```

---

### **Final Summary**
```
============================================================
CALIBRATION SUMMARY
============================================================
Sensors calibrated: 2/2
  Sensor 0 (44203220335053D0...): τ = 0.011234 × mV + -0.026341
  Sensor 1 (5520332035053D1A...): τ = 0.010987 × mV + -0.023156
============================================================
```

### Step 3: Interface Publishes Calibrated Data
```
Publishing torque sensor data via LCM...
[2.0s] Published 2000 messages | Rate: 1000.0 Hz | Latest: [0.1234, 0.2567]
```

Now the interface publishes **calibrated torque values (N⋅m)** instead of raw mV!

## Suggested Weights

For best calibration accuracy, use evenly-spaced weights:
- **0 grams** (no load - establishes zero point)
- **100 grams**
- **250 grams**
- **500 grams**
- **1000 grams** (1 kg)

Or adapt based on your load cell range.

## What Happens During Calibration

1. **For each weight:**
   - Sensor stabilizes for 0.5 seconds
   - 20 samples collected over 0.2 seconds
   - Average and standard deviation calculated
   - Torque computed: `τ = (mass_g/1000) × 9.81 × distance_m`

2. **After 5 points:**
   - Linear regression (numpy.polyfit)
   - R² calculated (should be > 0.95 for good fit)
   - Coefficients **automatically saved** to `torque_sensor_calibration.json`

3. **During operation:**
   - Every loop iteration (1000 Hz)
   - Read raw mV from shared memory
   - Apply: `torque = slope × mV + offset`
   - Publish calibrated value via LCM

## Calibration File Structure

Calibrations are saved to `torque_sensor_calibration.json` in the repo root:

```json
{
  "calibrations": {
    "44203220335053D0D1D0E2E031303132": {
      "slope": 0.011234,
      "offset": -0.026341,
      "distance_m": 0.15,
      "r_squared": 0.9998,
      "calibration_date": "2025-10-10 14:32:15"
    },
    "5520332035053D1A2E3F0E1E42424242": {
      "slope": 0.010987,
      "offset": -0.023156,
      "distance_m": 0.15,
      "r_squared": 0.9997,
      "calibration_date": "2025-10-10 14:35:22"
    }
  }
}
```

**Key features:**
- Keyed by **hardware ID** (Arduino's unique identifier)
- Calibration follows the sensor, not the USB port
- Survives reboots and repo moves
- Can manually edit/delete entries if needed

## Recalibrating a Sensor

To recalibrate an already-calibrated sensor:

1. Run the interface normally: `python sdk_interface/torque_sensor_interface.py`
2. When prompted "Use this saved calibration?", answer **'n'**
3. The interface will run a fresh calibration
4. New calibration **overwrites** the old one in the JSON file

Alternatively, manually delete the sensor's entry from `torque_sensor_calibration.json` before running the interface.

## Files

- **`calibration.py`** - Calibration routines
  - `get_distance_from_user()` - Prompts for distance
  - `calibrate_single_sensor()` - Interactive calibration for one sensor
  - `save_calibration_to_file()` - Saves calibration to JSON keyed by hardware ID
  - `load_calibration_from_file()` - Loads calibration from JSON by hardware ID

- **`torque_sensor_interface.py`** - Interface with automatic calibration:
  - Check for saved calibrations on startup (per hardware ID)
  - Prompt user to use saved or recalibrate
  - Automatically save calibrations after data collection
  - Store slope/offset for each sensor
  - Apply calibration in `read_torque_sensors()`

- **`torque_sensor_calibration.json`** - Calibration database (auto-generated)
  - Created in `torque_sensor_driver/` folder
  - Keyed by hardware ID
  - Contains slope, offset, distance, R², and calibration date

## Troubleshooting

**Low R² value (< 0.95):**
- Check sensor connections
- Ensure weights are accurate
- Verify load cell isn't saturated
- Make sure sensor has stabilized before each measurement

**Negative torque values:**
- Check weight placement direction
- Verify distance is correct
- Recalibrate with accurate zero point

**Sensor not responding:**
- Ensure `torque_sensor_receiver.py` is running
- Check shared memory connection
- Verify Arduino is connected and handshake succeeded
