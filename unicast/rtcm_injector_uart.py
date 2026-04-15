#!/usr/bin/env python3
"""
RTK RTCM Injector - VOXL2 (Direct UART)
=========================================
Deploy on every VOXL2 drone. Writes RTCM directly to F9P UART2.

- Receives RTCM3 frames via UDP unicast from the RPi base station
- Strips 4-byte sequence number and detects packet gaps
- Writes raw RTCM bytes directly to F9P Ultralight UART2
- Bypasses MAVLink/PX4 entirely — simpler path, fewer failure points

Data flow:
    UDP unicast :5005
        → this script
        → serial write to F9P UART2 (via USB breakout)
        → F9P processes RTCM corrections
        → F9P outputs RTK position on UART1 → PX4

Usage:
    python3 rtcm_injector_uart.py
    VIEW LOG:  cat /tmp/rtk_injector_uart.log

Install as service (see rtcm-injector-uart.service):
    sudo cp rtcm_injector_uart.py /home/root/rtcm_injector_uart.py
    sudo cp rtcm-injector-uart.service /etc/systemd/system/
    sudo systemctl enable --now rtcm-injector-uart

Notes:
    - F9P UART2 must have RTCM3 input enabled (configure via u-center)
    - PX4 reads position from F9P UART1 (J19) — no conflict
    - Dependency: pyserial (pip install pyserial)
"""

import socket
import struct
import serial
import time
import logging
import sys

# Configuration
SERIAL_PORT = "/dev/ttyUSB0"  # F9P UART2 via USB breakout — check: ls /dev/ttyUSB*
BAUD_RATE   = 115200          # Must match F9P UART2 config
UDP_PORT    = 5005            # Must match broadcaster
LOG_INTERVAL = 50             # Print status every N frames

#logging setup — logs to both terminal and file
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [INJECTOR-UART] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("/tmp/rtk_injector_uart.log"),
    ]
)
log = logging.getLogger(__name__)


def open_serial() -> serial.Serial:
    """Open serial port to F9P UART2, retry until available."""
    while True:
        try:
            ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1.0)
            log.info(f"Opened {SERIAL_PORT} @ {BAUD_RATE} baud")
            return ser
        except serial.SerialException as e:
            log.warning(f"Serial not ready: {e} - retrying in 3s")
            time.sleep(3)


def open_udp() -> socket.socket:
    """Bind UDP socket to receive unicast RTCM frames."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", UDP_PORT))
    sock.settimeout(2.0)
    log.info(f"Listening for RTCM on UDP :{UDP_PORT}")
    return sock


def main():
    sock = open_udp()
    ser  = open_serial()

    frame_count  = 0
    byte_count   = 0
    expected_seq = None

    log.info("RTK UART injector running - waiting for RTCM frames...")

    while True:
        try:
            data, addr = sock.recvfrom(2048)

            if len(data) < 5:
                log.warning(f"Packet too short ({len(data)} bytes) - skipping")
                continue

            seq_num = struct.unpack(">I", data[:4])[0]
            rtcm_data = data[4:]

            if expected_seq is not None and seq_num != expected_seq:
                gap = (seq_num - expected_seq) & 0xFFFFFFFF
                if gap <= 1000:
                    log.warning(f"UDP sequence gap: expected {expected_seq}, got {seq_num} ({gap} frames lost)")
                else:
                    log.warning(f"UDP sequence jump: expected {expected_seq}, got {seq_num} (counter reset?)")
            expected_seq = (seq_num + 1) & 0xFFFFFFFF

            ser.write(rtcm_data)

            frame_count += 1
            byte_count  += len(rtcm_data)

            if frame_count % LOG_INTERVAL == 0:
                log.info(
                    f"Written {frame_count} frames | "
                    f"{byte_count / 1024:.1f} KB total | "
                    f"last from {addr[0]} | seq {seq_num}"
                )

        except socket.timeout:
            log.warning("No RTCM received (2s timeout) - is base station up?")

        except serial.SerialException as e:
            log.error(f"Serial error: {e} - reconnecting...")
            try:
                ser.close()
            except Exception:
                pass
            ser = open_serial()

        except KeyboardInterrupt:
            log.info("Interrupted - shutting down")
            sock.close()
            ser.close()
            sys.exit(0)

        except Exception as e:
            log.error(f"Unexpected error: {e}")
            time.sleep(1)


if __name__ == "__main__":
    main()
