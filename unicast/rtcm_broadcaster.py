#!/usr/bin/env python3
"""
RTK Base Station - RTCM3 UDP Unicast Sender
Deploy on Raspberry Pi with F9P Helical connected via USB.

- Reads raw RTCM3 frames from F9P over serial using pyrtcm RTCMReader
- Sends each frame via UDP unicast to each drone in DRONE_IPS
- Prepends 4-byte sequence number for gap detection on receiver side

Usage:
    python3 rtcm_broadcaster.py
    VIEW LOG:  journalctl -u rtcm-injector -f
Config (edit below):
    SERIAL_PORT - F9P USB device, check with: ls /dev/ttyACM*
    BAUD_RATE   - must match F9P UART config (default 115200)
    DRONE_IPS   - list of static drone IPs to send corrections to
    UDP_PORT    - must match rtcm_injector.py on VOXL2

Install as service:
    sudo cp rtcm_broadcaster.py /home/pi/rtcm_broadcaster.py
    sudo cp rtcm-base.service /etc/systemd/system/
    sudo systemctl enable --now rtcm-base
"""

import collections
import os
import socket
import struct
import serial
import time
import logging
import sys

from pyrtcm import RTCMReader

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Configuration
SERIAL_PORT = "/dev/ttyACM0"   # F9P Helical USB. check: ls /dev/ttyACM*
BAUD_RATE   = 115200
DRONE_IPS   = [                # Static IPs of each drone on the network
    "172.20.57.61"
]
UDP_PORT     = 5005
LOG_INTERVAL = 50              # Print status every N frames

#logging setup — logs to both terminal and file
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [BASE] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(SCRIPT_DIR, "rtk_base.log")),
        #logging.FileHandler("/tmp/rtk_base.log"), use this on the pi
    ]
)
log = logging.getLogger(__name__)


def open_serial() -> serial.Serial:
    """Open serial port, retry until available."""
    while True:
        try:
            ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1.0)
            log.info(f"Opened {SERIAL_PORT} @ {BAUD_RATE} baud")
            return ser
        except serial.SerialException as e:
            log.warning(f"Serial not ready: {e} - retrying in 3s")
            time.sleep(3)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    ser = open_serial()

    byte_count = 0
    seq_num    = 0
    msg_types   = collections.Counter()

    targets = [(ip, UDP_PORT) for ip in DRONE_IPS]
    log.info(f"Sending RTCM3 unicast → {DRONE_IPS} :{UDP_PORT}")

    while True:
        try:
            reader = RTCMReader(ser)
            for raw_data, parsed_data in reader:
                if raw_data is None:
                    continue

                packet = struct.pack(">I", seq_num) + raw_data  #gap detection with seq_num

                for target in targets:
                    sock.sendto(packet, target)

                seq_num    = (seq_num + 1) & 0xFFFFFFFF
                byte_count += len(raw_data)

                msg_type = parsed_data.identity if parsed_data else "unknown"
                msg_types[msg_type] += 1

                if seq_num % LOG_INTERVAL == 0:
                    types = ", ".join(f"{t}:{c}" for t, c in msg_types.most_common(6))
                    log.info(
                        f"Sent {seq_num} frames → {len(targets)} drones | "
                        f"{byte_count / 1024:.1f} KB total | "
                        f"types: [{types}]"
                    )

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
