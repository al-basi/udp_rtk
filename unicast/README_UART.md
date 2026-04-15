# RTK Correction Relay — Direct UART Injector

Alternative to the MAVLink injector. Writes RTCM corrections directly to the F9P Ultralight's UART2 port, bypassing PX4 entirely.

```
F9P Helical (serial) → rtcm_broadcaster.py (base) → UDP unicast :5005
    → rtcm_injector_uart.py (VOXL2) → serial write → F9P UART2
    → F9P processes corrections → RTK Fix
    → F9P UART1 → PX4 (reads position as normal)
```

## When to use this

- Debugging: isolate whether the MAVLink path is causing problems
- Simpler setup: no pymavlink dependency, no fragmentation, no heartbeats
- Works even if voxl-mavlink-server is down

---

## F9P Ultralight Wiring

The F9P Ultralight has two UART ports:

| F9P Port | Connected to | Purpose |
|----------|-------------|---------|
| UART1 | VOXL2 J19 (GPS UART) | PX4 reads position data |
| UART2 | VOXL2 USB breakout (M0141) | This script sends RTCM corrections |

No conflict — PX4 and this script use different ports.

---

## F9P UART2 Configuration (u-center)

UART2 must be configured to accept RTCM3 input. Connect the F9P to a PC via USB and open u-center:

1. **View → Configuration View** (or press Ctrl+Shift+F9)
2. Go to **PRT (Ports)**
3. Select **UART2** from the dropdown
4. Set **Baudrate** to `115200`
5. Under **Protocol In**, enable **RTCM3**
6. Click **Send** to apply
7. Go to **CFG (Configuration)** → **Save current configuration** → **Send** to save to flash

Without this, the F9P will ignore RTCM data on UART2.

---

## Finding the Serial Port on VOXL2

### USB breakout (M0141)

The USB breakout shows up as a USB-serial device. To find it:

```bash
# List all USB serial devices
ls /dev/ttyUSB*

# If nothing shows up, try:
ls /dev/ttyACM*

# See what just appeared (plug in the USB cable, then run):
dmesg | tail -20
```

Typical result: `/dev/ttyUSB0`

### If multiple USB devices are connected

Identify which one is the F9P:

```bash
# Show all USB serial devices with details
ls -l /dev/serial/by-id/

# Or check vendor/product info
udevadm info /dev/ttyUSB0 | grep -E "VENDOR|MODEL"
```

u-blox devices typically show `u-blox` in the vendor string.

### J19 GPS UART (for reference, used by PX4)

The J19 connector on VOXL2 exposes a hardware UART, typically:

```bash
ls /dev/ttyHS*
```

Common: `/dev/ttyHS1` or `/dev/ttyHS2`. This is where PX4 reads the F9P — don't use this port for RTCM injection.

---

## Drone Setup (VOXL2)

### Dependencies

```bash
pip install pyserial
```

### Configure

Edit `rtcm_injector_uart.py`:

```python
SERIAL_PORT = "/dev/ttyUSB0"  # Update to match your USB breakout port
BAUD_RATE   = 115200          # Must match F9P UART2 baudrate
UDP_PORT    = 5005            # Must match broadcaster
```

### Test manually

```bash
python3 rtcm_injector_uart.py
```

You should see:
```
Opened /dev/ttyUSB0 @ 115200 baud
Listening for RTCM on UDP :5005
RTK UART injector running - waiting for RTCM frames...
Written 50 frames | 12.3 KB total | last from 192.168.1.100 | seq 49
```

### Install as service

```bash
sudo cp rtcm_injector_uart.py /home/root/rtcm_injector_uart.py
sudo cp rtcm-injector-uart.service /etc/systemd/system/
sudo systemctl enable --now rtcm-injector-uart
```

### View logs

```bash
# Live service logs
journalctl -u rtcm-injector-uart -f

# Log file
cat /tmp/rtk_injector_uart.log
```

---

## Verify RTK Fix

Even though RTCM bypasses PX4, PX4 still reads position from the F9P on UART1. Once the F9P gets RTK fix, PX4 sees it automatically.

```bash
voxl-mavlink-server-shell
```

Then:
```
gps status              # check fix type
listener sensor_gps     # fix_type: 5 = RTK float, 6 = RTK fixed
```

---

## Troubleshooting

| Problem | Check |
|---------|-------|
| `Serial not ready` in logs | Wrong port — run `ls /dev/ttyUSB*` and update SERIAL_PORT |
| Frames written but no RTK fix | F9P UART2 not configured for RTCM3 input — see u-center setup above |
| `Permission denied` on serial | Run as root, or add user to dialout group: `usermod -aG dialout root` |
| No RTCM received (timeout) | Base station not running, or wrong DRONE_IPS in broadcaster |
| RTK float but not fixed | Normal — wait 1-2 min with clear sky. Check base station has survey-in complete |
