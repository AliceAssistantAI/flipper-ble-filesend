#!/usr/bin/env python3
"""BLE receiver for the Flipper Zero "BLE File Send" app.

Listens for the Flipper (Nordic UART Service 6e400001-b5a3-f393-e0a9-e50e24dcca9e),
accepts the file stream and saves it into --outdir (default ./received).

Requires:  pip install bleak      (or: uv run --with bleak flipper_ble_receive.py)

Usage:
  python flipper_ble_receive.py --list            # scan for Flippers
  python flipper_ble_receive.py                   # grab first Flipper found
  python flipper_ble_receive.py --name FlipperABC # by advertised name
  python flipper_ble_receive.py --address AA:BB:CC:DD:EE:FF
"""

import argparse
import asyncio
import base64
import os
import re
import sys
import zlib
from urllib.parse import unquote

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    sys.exit("bleak not installed — run:  pip install bleak   (or uv run --with bleak ...)")

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"   # we write here
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"   # we subscribe here
ADV_UUID_16 = "0000fdf0-0000-1000-8000-00805f9b34fb"


class Receiver:
    def __init__(self, outdir):
        self.client = None
        self.outdir = outdir
        self.buf = b""
        self.f = None
        self.path = None
        self.size = 0
        self.got = 0
        self.crc = 0
        self.done = asyncio.Event()
        self.aborted = False

    def unique(self, name):
        name = re.sub(r"[^\w.\- ]+", "_", name) or "received.bin"
        p = os.path.join(self.outdir, name)
        i = 1
        stem, ext = os.path.splitext(name)
        while os.path.exists(p):
            p = os.path.join(self.outdir, f"{stem}.{i}{ext}")
            i += 1
        return p

    def ack(self, client, q):
        asyncio.get_event_loop().create_task(
            client.write_gatt_char(NUS_RX, f"A {q}\n".encode(), response=True))

    def handle_line(self, client, line):
        if line.startswith("FBS1 "):
            m_n = re.search(r"n=(\S+)", line)
            m_s = re.search(r"s=(\d+)", line)
            name = unquote(m_n.group(1)) if m_n else "received.bin"
            self.size = int(m_s.group(1)) if m_s else 0
            self.path = self.unique(name)
            self.f = open(self.path + ".part", "wb")
            self.got, self.crc = 0, 0
            print(f"receiving {name} ({self.size} bytes) -> {self.path}")
            self.ack(client, 0)
        elif line.startswith("C "):
            m = re.match(r"C q=(\d+) d=(\S*)", line)
            if not m:
                return
            raw = base64.b64decode(m.group(2) + "==")
            if self.f:
                self.f.write(raw)
                self.crc = zlib.crc32(raw, self.crc)
                self.got += len(raw)
                if self.size:
                    pct = self.got * 100 // self.size
                    print(f"\r  {pct:3d}%  {self.got}/{self.size}", end="", flush=True)
            self.ack(client, int(m.group(1)))
        elif line.startswith("FBS0 "):
            m = re.match(r"FBS0 q=(\d+) c=([0-9a-fA-F]{8}) k=(\d+)", line)
            if not m:
                return
            want = int(m.group(2), 16)
            self.ack(client, int(m.group(1)))
            print()
            if self.f:
                self.f.close()
                self.f = None
            if want == self.crc:
                os.replace(self.path + ".part", self.path)
                print(f"OK  saved {self.path}  ({self.got} bytes, crc {want:08x} verified)")
            else:
                print(f"CRC MISMATCH: got {self.crc:08x} want {want:08x} — kept {self.path}.part")
            self.done.set()
        elif line == "ABRT":
            print("\ntransfer aborted by Flipper")
            if self.f:
                self.f.close()
                self.f = None
            self.aborted = True
            self.done.set()

    def on_notify(self, _char, data: bytearray):
        self.buf += bytes(data)
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            line = line.decode(errors="replace").strip("\r")
            if line:
                self.handle_line(self.client, line)


async def find_client(args):
    if args.address:
        return args.address
    print("scanning (5s)...")
    devices = await BleakScanner.discover(timeout=5.0)
    if args.list:
        for d in devices:
            print(f"  {d.address}  {d.name}")
        sys.exit(0)
    if args.name:
        cands = [d for d in devices if (d.name or "").startswith(args.name)]
    else:
        cands = [
            d for d in devices
            if ADV_UUID_16 in (d.metadata or {}).get("uuids", [])
            or (d.name or "").lower().startswith("flipper")
        ]
    if not cands:
        sys.exit("no Flipper found — run with --list, or pass --address")
    return cands[0].address


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address")
    ap.add_argument("--name", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("-o", "--outdir", default="received")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    addr = await find_client(args)
    rx = Receiver(args.outdir)
    print(f"connecting to {addr} ...")
    async with BleakClient(addr, timeout=30.0) as client:
        rx.client = client
        try:
            mtu = client.mtu_size
        except Exception:
            mtu = 23
        await client.start_notify(NUS_TX, rx.on_notify)
        await client.write_gatt_char(NUS_RX, f"M {mtu}\n".encode(), response=True)
        print(f"connected (MTU {mtu}). Press OK on the Flipper to start the transfer.")
        await asyncio.wait_for(rx.done.wait(), timeout=None)
        await client.stop_notify(NUS_TX)


asyncio.run(main())
