# Torque Sensor Driver

**Author:** Jared Grinberg

Multi-sensor torque measurement system with Arduino Due, Python data acquisition, and optional LCM middleware integration.

## Overview

This is a **modular torque sensor driver** for Arduino-based load cell sensors, developed as part of the ARC Bridge robotics framework. The driver is designed to be **flexible and reusable** across different applications:

- **Standalone use:** Access sensor data via shared memory from any Python application (supports unlimited sensors)
- **LCM integration:** Optional middleware layer for distributed systems
- **ARC Bridge integration:** Demonstrated with the arm2dof robot example in MuJoCo (currently 2 sensors) (https://github.com/ARCaD-Lab-UM/arc-bridge)

## Supported Platforms
- macOS
- Linux

Windows compatibility has not been tested but should work in theory.

**Key Features:**
- Multi-sensor support with automatic discovery
- Hardware ID-based sensor identification
- Real-time data streaming via shared memory ring buffers
- Automatic calibration with persistence
- Optional LCM middleware layer
- Debugging tools (plotter, logger)

**Note on sensor count:** The core driver (shared memory layer) supports **unlimited sensors**. The current LCM integration with ARC Bridge is configured for **2 sensors** to match the arm2dof robot example. Extending to N sensors requires updating the LCM message definition (`arm2dof_state_t.lcm`), which is planned for future work.

## Dependencies

Install required packages:
```bash
pip install -r requirements.txt
```

See `requirements.txt` for details on optional dependencies (LCM, GUI tools).

## Architecture Overview (with ARC Bridge)

The torque sensor integration follows the same pattern as real robot hardware (like tron1):

```
[Arduino 1] ─┐
[Arduino 2] ─┤ Serial USB
             ↓
[torque_sensor_receiver.py]
             ↓
    Shared Memory (Ring Buffer)
             ↓
[torque_sensor_interface.py]  ← New middleware layer
             ↓
    LCM Messages (torque_sensors topic)
             ↓
[arm2dof_bridge.py] ← LCM Subscriber
             ↓
    LCM Messages (arm2dof_state topic)
             ↓
[MATLAB Controller]
```

## Components

### Arduino Firmware

#### **torque_sensor_daq_w_handshake.ino** (in `torque_sensor_daq_w_handshake/` folder)
- **Purpose:** Arduino firmware for load cell data acquisition
- Supports Arduino Due with ADS127L21-EVM ADC
- Implements hardware ID handshaking protocol
- Binary framed serial communication with checksums
- Upload this to each Arduino Due before using the Python driver

### Core Driver (Standalone - No dependencies on ARC Bridge)

#### 1. **torque_sensor_receiver_w_handshake_serial_only.py**
- **Purpose:** Raw sensor data acquisition
- Discovers Arduino Due devices via USB
- Performs handshake using hardware unique IDs
- Reads binary framed data from each sensor
- Writes data to **shared memory** (one block per sensor)
- Creates `torque_sensors_registry.txt` mapping shared memory names to hardware IDs
- **Can be used standalone** - any Python application can read from shared memory

#### 2. **calibration.py**
- **Purpose:** Convert raw mV to calibrated torque (N⋅m)
- Interactive calibration with linear regression
- Hardware ID-based calibration persistence
- Automatic save/load functionality

#### 3. **torque_sensor_plotter.py** (Optional debugging tool)
- **Purpose:** Real-time visualization
- PyQt5 GUI for plotting sensor data
- Reads directly from shared memory

#### 4. **torque_sensor_logger.py** (Optional debugging tool)
- **Purpose:** Data logging to CSV
- Reads directly from shared memory
- Useful for offline analysis

### LCM Integration Layer (Optional - Only for distributed systems)

#### 5. **torque_sensor_interface.py**
- **Purpose:** LCM middleware
- Reads torque sensor registry file
- Connects to shared memory blocks
- Reads latest torque values from ring buffers
- **Publishes LCM messages** on `torque_sensors` topic at 1000 Hz
- Similar to `tron1_sdk_interface.py` (reads SDK → publishes LCM)
- **Only needed if using LCM** - skip this for standalone shared memory access

### ARC Bridge Integration (Example usage)

#### 6. **arm2dof_bridge.py** (in `../bridges/`)
- **Purpose:** Example consumer of torque sensor data
- **Subscribes to LCM** `torque_sensors` topic
- Receives external torque data via `torqueSensorHandler()` callback
- Falls back to MuJoCo simulated torque sensors if no external data
- Publishes complete robot state to `arm2dof_state` topic

## Usage Scenarios

### Scenario 1: Standalone (Direct Shared Memory Access)

**Use when:** You want to integrate torque sensors into your own Python application without LCM.

**Supports:** Unlimited sensors (only limited by USB ports and memory)

```python
# Your custom application
from multiprocessing import shared_memory
import numpy as np

# Read registry
with open('torque_sensors_registry.txt', 'r') as f:
    shm_name, hw_id = f.readline().strip().split(',')

# Connect to shared memory
shm = shared_memory.SharedMemory(name=shm_name)
buffer = np.ndarray((3 + 10000 * 2,), dtype=np.float64, buffer=shm.buf)

# Read latest value
write_idx = int(buffer[0])
if write_idx > 0:
    idx = (write_idx - 1) % 10000
    torque_value = buffer[3 + idx * 2 + 1]
    print(f"Latest torque: {torque_value} mV")
```

**Run:**
1. `python torque_sensor_receiver_w_handshake_serial_only.py`
2. Your custom Python script

### Scenario 2: LCM Integration (Any LCM-based system)

**Use when:** You have a distributed system using LCM (not necessarily ARC Bridge).

**Current limitation:** The provided `torque_sensor_interface.py` uses `arm2dof_state_t` LCM message, which is configured for **2 sensors**. For more sensors, you'll need to define a custom LCM message type or modify the existing one.

**Run:**
1. `python torque_sensor_receiver_w_handshake_serial_only.py`
2. `python torque_sensor_interface.py` (currently supports 2 sensors via LCM)
3. Your LCM subscriber application (subscribe to `torque_sensors` topic)

### Scenario 3: Full ARC Bridge Integration

**Use when:** Integrating with the complete ARC Bridge robotics framework.

**Configured for:** 2 sensors (shoulder and elbow on arm2dof robot)

See "Running the System" section below.

## Running the System (Full ARC Bridge Integration)

### Terminal 1: Start Torque Sensor Receiver
```bash
python torque_sensor_receiver_w_handshake_serial_only.py
```
This will:
- Auto-detect all connected Arduino Due devices
- Perform handshake with each sensor
- Create shared memory blocks
- Write `torque_sensors_registry.txt`

### Terminal 2: Start Torque Sensor Interface
```bash
cd torque_sensor_driver
python torque_sensor_interface.py
```
This will:
- Read registry file
- Connect to shared memory
- Publish torque data via LCM at 1000 Hz

### Terminal 3: Start Robot Simulation
```bash
python robot_mujoco.py --robot arm2dof
```
This will:
- Start MuJoCo simulation
- Subscribe to `torque_sensors` LCM topic
- Merge external torque data with simulated joint states
- Publish complete state to `arm2dof_state` topic

### Terminal 4: Start Controller (Future)
```bash
# Your MATLAB or Python controller subscribes to arm2dof_state
# and publishes to arm2dof_control
```

## Data Flow Details

### LCM Topics

**`torque_sensors` (Published by torque_sensor_interface.py)**
- Type: `arm2dof_state_t`
- Only `torque_sensor[2]` field is populated
- Other fields are zero/empty

**`arm2dof_state` (Published by arm2dof_bridge.py)**
- Type: `arm2dof_state_t`
- All fields populated:
  - `qj_pos[2]` - Joint positions (from MuJoCo)
  - `qj_vel[2]` - Joint velocities (from MuJoCo)
  - `qj_tau[2]` - Joint torques (from MuJoCo)
  - `torque_sensor[2]` - **External torque sensors** (from LCM if available, else MuJoCo)
  - `ee_pos[3]` - End effector position (computed via forward kinematics)

**`arm2dof_control` (Subscribed by arm2dof_bridge.py)**
- Type: `arm2dof_control_t`
- Controller commands (future work)

## Why This Architecture?

### Advantages of LCM Interface Layer:
1. **Consistency** - Matches tron1's hardware integration pattern
2. **Modularity** - Sensor interface is separate from bridge
3. **Network-capable** - Can run on different machines
4. **Multi-subscriber** - Multiple programs can receive torque data
5. **Clean separation** - Bridge doesn't know about shared memory

### Comparison to Direct Shared Memory:
- **Old**: Bridge directly reads shared memory
- **New**: Interface reads shared memory → publishes LCM → bridge subscribes
- **Benefit**: Bridge code is simpler and follows existing patterns

## Files Modified/Created

### Created (in `torque_sensor_driver/`):
- `torque_sensor_interface.py`
- `torque_sensor_receiver_w_handshake_serial_only.py`
- `torque_sensor_plotter.py`
- `torque_sensor_logger.py`
- `calibration.py`
- `README.md` (this file)
- `CALIBRATION_GUIDE.md`

### Modified:
- `bridges/arm2dof_bridge.py` - Added LCM subscription and torque visualization

### Unchanged (still used):
- `torque_sensor_receiver_w_handshake_serial_only.py`
- `torque_sensors_registry.txt` (created by receiver)
- `lcm_types/arm2dof_state_t.lcm`
- `lcm_types/arm2dof_control_t.lcm`

## Testing Without Physical Sensors

The bridge automatically falls back to MuJoCo's simulated torque sensors if:
- `torque_sensor_interface.py` is not running, OR
- No LCM messages are received on `torque_sensors` topic

This allows you to test the simulation without physical hardware connected.

## Torque Sensor Visualization

The arm2dof bridge includes **real-time visualization** of torque sensor values in MuJoCo:

- **Cyan curved arrow** at shoulder joint - magnitude proportional to shoulder torque
- **Magenta curved arrow** at elbow joint - magnitude proportional to elbow torque
- Arrow direction shows torque direction:
  - **Counterclockwise (CCW)** for positive torque
  - **Clockwise (CW)** for negative torque
- Arc thickness and radius make visualization highly visible

This provides immediate visual feedback when you push on your physical load cell sensor!

**Visual Demo:**
```
Push load cell → Torque value increases → Curved arrow grows in MuJoCo viewer
Release → Torque drops → Curved arrow shrinks
Push opposite direction → Arrow curves the other way
```

**To adjust visualization:**
Edit `bridges/arm2dof_bridge.py` line 30:
```python
self.vis_torque_arc_radius = 0.08  # Distance from joint (meters)
```

## Demo: Torque Sensor Visualization (No Controller Needed!)

Since torque sensors are **passive measurement devices**, we've added visualization to prove the integration works:

**To test the full pipeline:**

1. **Terminal 1:** `cd torque_sensor_driver && python torque_sensor_receiver_w_handshake_serial_only.py`
2. **Terminal 2:** `cd torque_sensor_driver && python torque_sensor_interface.py`
3. **Terminal 3:** `python robot_mujoco.py --robot arm2dof`
4. **Push on your load cell** → Watch curved arrows grow/shrink in MuJoCo viewer!

This proves:
- ✅ Arduino → Python communication works
- ✅ Shared memory working
- ✅ LCM interface working
- ✅ Bridge receiving and processing sensor data
- ✅ Real-time visualization in MuJoCo

**No robot control needed** - sensors are visualized, not controlling anything (which is correct behavior for passive sensors).

## Future: Adding a Controller (Optional)

If you want to develop a controller that uses torque data:

1. Create Python/MATLAB controller
2. Subscribe to `arm2dof_state` (includes torque_sensor field)
3. Publish to `arm2dof_control` (desired joint torques/positions)
4. Implement control law (PD, impedance, etc.)

But for demonstrating sensor integration, visualization is sufficient!
