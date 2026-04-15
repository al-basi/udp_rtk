#!/usr/bin/env python3
"""
RTK RTCM Injector - VOXL2 (Unicast)
Deploy on every VOXL2 drone

- Receives RTCM3 frames via UDP unicast from the RPi base station
- Strips 4-byte sequence number and detects packet gaps
- Injects each frame into local PX4 as GPS_RTCM_DATA MAVLink messages
  with correct fragmentation flags for messages >180 bytes
- PX4 automatically forwards corrections to the F9P Ultralight rover

Data flow:
    UDP unicast :5005
        → this script
        → pymavlink GPS_RTCM_DATA
        → udpout:127.0.0.1:14550
        → voxl-mavlink-server
        → PX4
        → F9P Ultralight (serial)
        → RTK Fix

Usage:
    python3 rtcm_injector.py
    VIEW LOG:  journalctl -u rtcm-injector -f

Install as service (see rtcm-injector.service):
    sudo cp rtcm_injector.py /home/root/rtcm_injector.py
    sudo cp rtcm-injector.service /etc/systemd/system/
    sudo systemctl enable --now rtcm-injector

Notes:
    - GPS_RTCM_DATA flags field encodes fragmentation and sequence info
    - Heartbeat sent every second to keep voxl-mavlink-server link alive
    - Runs entirely on localhost - no drone IP config required
"""

import socket
import struct
import time
import logging
import sys
from pymavlink import mavutil

# Configuration
UDP_PORT     = 5005     # Must match broadcaster
MAVLINK_PORT = 14550    # voxl-mavlink-server port 
LOG_INTERVAL = 50       # Print status every N frames

#logging setup — logs to both terminal and file
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [INJECTOR] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("/tmp/rtk_injector.log"),
    ]
)
log = logging.getLogger(__name__)

_seq_id = 0


def connect_mavlink() -> mavutil.mavudp:
    """Connect to local PX4 via voxl-mavlink-server. Retries until ready."""
    while True:
        try:
            mav = mavutil.mavlink_connection(
                f'udpout:127.0.0.1:{MAVLINK_PORT}',
                source_system=255,
                source_component=190
            )
            mav.mav.heartbeat_send(
                mavutil.mavlink.MAV_TYPE_GCS,
                mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                0, 0, 0
            )
            time.sleep(1)
            log.info(f"MAVLink connected - localhost:{MAVLINK_PORT}")
            return mav
        except Exception as e:
            log.warning(f"MAVLink connect failed: {e} - retrying in 3s")
            time.sleep(3)


def open_udp() -> socket.socket:
    """Bind UDP socket to receive unicast RTCM frames."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", UDP_PORT))
    sock.settimeout(2.0)
    log.info(f"Listening for RTCM on UDP :{UDP_PORT}")
    return sock


def inject_rtcm(mav, data: bytes):
    """
    Inject raw RTCM bytes into PX4 as GPS_RTCM_DATA MAVLink messages.

    Flags field encoding (per MAVLink spec):
        Bit 0:    1 if message is fragmented (multiple chunks needed)
        Bits 1-2: fragment index (0-3) aka which chunk of the message this is
        Bits 3-7: sequence number  aka which RTCM frame this is
    """
    global _seq_id

    num_chunks = (len(data) + 179) // 180

    if num_chunks > 4:
        log.warning(
            f"RTCM frame too large for MAVLink: {len(data)} bytes "
            f"({num_chunks} chunks needed, max 4) - skipping"
        )
        return

    fragmented = 1 if num_chunks > 1 else 0

    for i in range(num_chunks):
        chunk = data[i * 180 : (i + 1) * 180]
        padded = bytearray(chunk.ljust(180, b'\x00'))
        flags = fragmented | (i << 1) | (_seq_id << 3)

        mav.mav.gps_rtcm_data_send(
            flags,
            len(chunk),
            padded
        )

    _seq_id = (_seq_id + 1) & 0x1F


def main():
    sock = open_udp()
    mav  = connect_mavlink()

    last_hb      = time.time()
    frame_count  = 0
    byte_count   = 0
    expected_seq = None

    log.info("RTK injector running - waiting for RTCM frames...")

    while True:
        now = time.time()
        if now - last_hb >= 1.0:
            mav.mav.heartbeat_send(
                mavutil.mavlink.MAV_TYPE_GCS,
                mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                0, 0, 0
            )
            last_hb = now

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

            inject_rtcm(mav, rtcm_data)
            frame_count += 1
            byte_count  += len(rtcm_data)

            if frame_count % LOG_INTERVAL == 0:
                log.info(
                    f"Injected {frame_count} frames | "
                    f"{byte_count / 1024:.1f} KB total | "
                    f"last from {addr[0]} | seq {seq_num}"
                )

        except socket.timeout:
            log.warning("No RTCM received (2s timeout) - is base station up?")

        except KeyboardInterrupt:
            log.info("Interrupted - shutting down")
            sock.close()
            sys.exit(0)

        except Exception as e:
            log.error(f"Error: {e} - reconnecting MAVLink...")
            try:
                mav = connect_mavlink()
            except Exception:
                pass


if __name__ == "__main__":
    main()
