# BLE File Send (Flipper Zero FAP)

Live web page (no install, works both directions):
https://aliceassistantai.github.io/flipper-ble-filesend/

**Download:** grab the latest release (built against the current
Flipper firmware release — see Releases) and copy it to
`SD/apps/ble_filesend/ble_filesend.fap`.
Current build target: firmware **1.5.1** (API 88.2).

Pick **any file on the SD card** and beam it over **Bluetooth LE** to a
nearby device (phone/laptop). Flipper acts as a BLE GATT peripheral using
the Nordic UART Service, so any stock GATT client can talk to it; the
included Python script makes it one command.

## Build

Needs the official firmware tree (API 88.5+, built from `b5c0f59`):

```bash
./fbt fap_ble_filesend
# -> build/f7-c1-firmware-D/.extapps/ble_filesend.fap  (or f7-...-DC)
```

Copy the `.fap` to the SD card at `apps/ble_filesend/` (with `btsend_10px.png`
next to it is not needed — the icon is embedded). Or flash directly:
`./fbt launch APPSRC=applications_user/ble_filesend`.

## Use — option A: no install (Web Bluetooth, both directions)

`receiver/web/ble_filesend.html` runs in Chrome/Edge (Android or desktop) —
nothing to install. Web Bluetooth needs a secure context, so serve it over
`http://localhost` or `https`:

```bash
cd receiver/web && python3 -m http.server 8080
# phone: host on any https page (e.g. GitHub Pages) — file:// won't work
```

The app now starts with a mode dialog:

- **Send** (center): pick any SD file, press OK → the page downloads it
  (CRC verified client-side).
- **Receive** (right): the app just advertises and listens. On the page,
  connect, choose a file, press **Send to Flipper** → it is written to
  `/ext/<name>` on the SD card (auto-renamed `_1`, `_2`… if it exists),
  CRC verified on the Flipper before it says DONE. One connection keeps
  working for more files.

(Safari/iOS has no Web Bluetooth — use option B there.)

> Note: Flipper Zero's radio (STM32WB55) is BLE-only — there is no Bluetooth
> Classic, so the OS-level "Send via Bluetooth" (OBEX/OPP) used by phone file
> sharing is not possible on this hardware. Web Bluetooth is the closest
> zero-install option.

## Use — option B: Python receiver

1. On the receiving computer:
   ```bash
   uv run --with bleak receiver/flipper_ble_receive.py --list   # find Flipper
   uv run --with bleak receiver/flipper_ble_receive.py          # wait + receive
   ```
   (or `pip install bleak` and use plain `python`)
2. On the Flipper: Applications → Bluetooth → **BLE File Send**.
   The file browser shows everything on the SD card (`*`, no extension
   filter). Pick a file → screen shows the BLE name and waits for a client.
3. The receiver connects (subscribes TX, writes RX), then press **OK** on
   the Flipper → transfer starts; progress + % on screen.
   **Back** cancels. **OK** after finish/error returns to Ready for the
   next file/client.
4. Received files land in `./received/` (`-o` to change), CRC32-verified;
   `.part` files are kept if the CRC mismatches or the transfer aborts.

Works with any BLE central that can write/receive on NUS
(`6e400001-b5a3-f393-e0a9-e50e24dcca9e`, RX `...0002`, TX `...0003`) —
nRF Connect on a phone also receives the lines, you just have to reassemble
base64 yourself.

## Wire protocol

ASCII lines, `\n`-terminated, chunked to `MTU-3`, one **ACK** per chunk
(Flipper pauses up to 5 s waiting for each ACK):

```
Flipper → client:
  FBS1 q=0 n=<percent-encoded filename> s=<total bytes>
  C q=<seq> d=<base64 chunk>            (repeated)
  FBS0 q=<seq+1> c=<crc32 of whole file, hex> k=<chunk count>
  ABRT                                   (user cancelled)
client → Flipper:
  M <mtu>                                (sent once after connect)
  A <q>                                  (ACK for header/chunk/end line)
  Q                                      (client wants to abort)
```

CRC32 is the standard `zlib.crc32`/`crc32_calc_buffer` polynomial, chained
over the **decoded** bytes.

## Files

- `ble_filesend.c` — app: file browser, views, transfer worker thread,
  base64 + line framing, CRC trailer.
- `filesend_service.c/.h` — NUS GATT service + BLE profile (raw ACI event
  handler for RX writes, MTU, CCCD subscription).
- `ble_wire.h` — HCI event codes + raw packet structs mirrored for FAPs
  (BLE constants come from the SDK's real `ble_defs.h`).
- `receiver/flipper_ble_receive.py` — bleak-based receiver (tested headlessly
  against the exact wire format).
- `receiver/web/ble_filesend.html` — zero-install Web Bluetooth receiver
  (CRC/framing/ACK logic unit-tested headless in node against zlib).
- `application.fam` — EXTERNAL app manifest (appdir: `ble_filesend`).

## Protocol

Frame: one ASCII line per `\n`; base64 payloads; BLE writes may fragment and
are reassembled by the line framer (256-char lines max).

Flipper → client: `FBS1 q=0 n=<url-encoded name> s=<bytes>`, then
`C q=<n> d=<base64>` per chunk, then `FBS0 q=<n> c=<crc32-hex> k=<count>`.
The client acknowledges every line with `A <q>` on the RX characteristic.

Client → Flipper (receive mode): the same three line types written to RX.
The Flipper answers `A <q> m=<max_write>` (m = largest ATT write it accepts,
so a Web Bluetooth sender can size its fragments), `DONE` after the CRC
checks, or `ERR <reason>` (partial file deleted). Client sends `Q` to abort.
Received files are sanitized to `[A-Za-z0-9._ -]` and land in `/ext/`.

## Notes / limits

- Non-bonding, no pairing — convenient but open: anyone in range can connect
  while advertising (only while this app is in the foreground). Only send
  files you're fine to share.
- Throughput is ACK-per-chunk (~180 B payload per 247-byte notification at
  MTU 247); a 1 MB file takes a few minutes. Fine for saves, sub-GHz
  captures, NFC dumps.
- Built and API-checked against firmware `b5c0f59` (API 88.5). The protocol
  and base64/CRC paths are unit-tested on the host; the BLE radio side has
  not yet been exercised on real hardware.
