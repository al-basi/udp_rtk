# RTK Correction Relay (Unicast)

RTCM3 corrections from a u-blox F9P base station to PX4 drones over UDP unicast.

```
F9P Helical (serial) → rtcm_broadcaster.py (base) → UDP unicast :5005
    → rtcm_injector.py (VOXL2) → MAVLink GPS_RTCM_DATA → voxl-mavlink-server
    → PX4 → F9P Ultralight (serial) → RTK Fix
```

## Base Station Setup (Raspberry Pi)

### Dependencies

```bash
pip install pyserial pyrtcm
```

### Configure

Edit `rtcm_broadcaster.py`:

```python
SERIAL_PORT = "/dev/ttyACM0"   # F9P USB — check: ls /dev/ttyACM*
BAUD_RATE   = 115200
DRONE_IPS   = [
    "192.168.1.101",
    "192.168.1.102",
    "192.168.1.103",
    "192.168.1.104",
]
UDP_PORT = 5005
```

### Test manually

```bash
python3 rtcm_broadcaster.py
```

### Install as service

```bash
sudo cp rtcm_broadcaster.py /home/pi/rtcm_broadcaster.py
sudo cp rtcm-base.service /etc/systemd/system/
sudo systemctl enable --now rtcm-base
```

### View logs

```bash
# Live logs
journalctl -u rtcm-base -f

# Log file (same directory as script)
cat rtk_base.log
```

---

## Drone Setup (VOXL2)

### Dependencies

```bash
pip install pymavlink
```

### Configure

Edit `rtcm_injector.py`:

```python
UDP_PORT     = 5005     # Must match broadcaster
MAVLINK_PORT = 14550    # voxl-mavlink-server GCS port
```

### Verify voxl-mavlink-server port

```bash
cat /etc/modalai/voxl-mavlink-server.conf
```

Make sure `MAVLINK_PORT` matches the GCS UDP port in the config.

### Test manually

```bash
python3 rtcm_injector.py
```

### Install as service

```bash
sudo cp rtcm_injector.py /home/root/rtcm_injector.py
sudo cp rtcm-injector.service /etc/systemd/system/
sudo systemctl enable --now rtcm-injector
```

### View logs

```bash
# Live logs
journalctl -u rtcm-injector -f

# Log file
cat /tmp/rtk_injector.log
```

---

## PX4 Parameters

Make sure the F9P Ultralight is configured as a GPS in PX4:

- `GPS_1_CONFIG` — set to the serial port the F9P is connected to
- `GPS_1_PROTOCOL` — set to `u-blox` (or auto)

---

## Debugging

### Check if RTCM reaches PX4

Open PX4 console on VOXL2:

```bash
voxl-mavlink-server-shell
```

Then run:

```
gps status          # shows RTCM bytes received
mavlink status      # shows incoming message counts
listener sensor_gps # shows fix type (5 = RTK float, 6 = RTK fixed)
```

### Check service status

```bash
# Base station
sudo systemctl status rtcm-base

# Drone
sudo systemctl status rtcm-injector
```

### Common issues

- **No RTCM received on drone** — check that DRONE_IPS in broadcaster matches the drone's actual IP
- **MAVLink connect failed** — verify voxl-mavlink-server is running: `systemctl status voxl-mavlink-server`
- **GPS status shows no RTCM bytes** — check MAVLINK_PORT matches voxl-mavlink-server config
- **RTK float but not fixed** — normal during convergence, wait 1-2 minutes with clear sky view

---

## Testing on Windows (base station only)

The broadcaster also runs on Windows for bench testing:

```
pip install pyserial pyrtcm
```

Edit `SERIAL_PORT` to your COM port:

```python
SERIAL_PORT = "COM3"   # Check Device Manager → Ports
```

Log file writes to the same directory as the script (`rtk_base.log`).
