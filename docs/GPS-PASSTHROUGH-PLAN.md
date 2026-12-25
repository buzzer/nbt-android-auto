# Plan: NBT position to CarPlay (iAP2 LocationInformation)

<!-- SPDX-License-Identifier: GPL-3.0-only -->

Status: **superseded** (2026-12-25): valinet's release 2026.12.24.150 already has this (menu Navigation > "Offer
CarPlay / Android Auto data from vehicle's GPS", docs/CARPLAY.md there), including dead reckoning. The analysis
below (2026-12-21) describes this fork's tree; nothing of it was implemented here.

Goal: pass the position of the NBT (the GNSS receiver behind the BMW antenna, possibly with dead reckoning) to the
iPhone as NMEA sentences in iAP2 `LocationInformation`, so CarPlay navigation positions better in tunnels and with a
poor iPhone fix.

## 1. Findings

### 1.1 Location in the repository: nothing

- A search for `nmea`, `LocationInformation`, `gnss`, `gps` finds only a third-party hit (`ffmpeg/config.h`) and one
  comment in `src/android_auto/knob/ref/car/ccs_input.cpp:17` ("GPS arrived with no key"). That comment is about a MOST
  message of the controller, not a position.
- `src/carplay/cp_iap2.c` knows neither `StartLocationInformation`, `LocationInformation` nor
  `StopLocationInformation`, and has no location component. **Missing entirely, not even a stub.**

### 1.2 How the head unit talks to the CarPlay session

- `nbt_carplay` (`src/carplay/nbt_carplay.c`, GPLv3, its own process): USB/NCM or wireless, then `iap2_run()`
  (`cp_iap2.c:1229`), then AirPlay (`cp_airplay.c`). iAP2 runs on the control session (`CONTROL = 10`,
  `cp_iap2.c:39`); wireless first over Bluetooth RFCOMM (`radxa/nbt-bridge.py`), later inside the AirPlay tunnel
  (stream 130, `cp_airplay.c:1454`).
- Sending: `csm_send(l, id, params, n)` (`cp_iap2.c:144`), parameter helpers `prm*` (`:169-210`). Receiving:
  `on_message()` (`:964-1102`).
- `send_identification()` (`cp_iap2.c:233-323`): `sent[]` (`:235`) lists the messages we send, `taken[]` (`:241`) the
  ones we accept; components: 10 external accessory, 16 / 17 transport, 18 HID, 30 route guidance, 24 wireless. When
  the iPhone rejects the identification (`0x1d03`, `:1001`) it is sent again without the phone messages (`l->basic`,
  `:1011`).
- `start_control()` (`:353-409`) sends the `Start*` messages after authentication.
- The loop in `iap2_run` (`:1252-1290`) reads with a 300 ms timeout and then runs `commands(l)` and `nav_write()`:
  the natural place for a 1 Hz tick.

### 1.3 Vehicle data paths that exist (all read-only; IPC through RAM files `/fs/ram3/nbt-*`)

| Source | Where | What |
|---|---|---|
| CDS properties in the HmiMain3D plugin (`cdsAddPropertyChangedEventHandler`) | `src/idrive/aa_entry_plugin.cpp:665-910` (`cdsLog`, `onGear`, `kTripNames`, `CdsSubscribe::run`) | `driving.gear`, `sensors.PDCStatus`, `controls.headlights`, `driving.keyPosition`, `hmi.display`, `communication.currentCallInfo`, `driving.speedActual` (`:847`), consumption, fuel, temperatures; files `nbt-aa-gear`, `-pdc`, `-headlights`, `-trip` |
| MOST over DSI (`DsiClient`, `libsys_dsi_colibry` by dlopen) | `src/android_auto/knob/ref/dsi_client.hpp`, `ref/most/client.hpp` (observer only: "nothing is ever sent to a function block") | controller keys (E5, 15), cluster E0/00 (trip computer, `nbt_knob.cpp:2445`), cluster lists CA, telephone 50/01, audio 54 |
| Cluster output | `src/android_auto/knob/nbt_cluster.cpp` (FBlock 0x82 HUDTerminal) | output only |
| Night mode | `cp_airplay.c:1357-1410` (`airplay_night_poll`) | example of "file to CarPlay command" |
| Guidance arrows | `cp_iap2.c:793-855` `nav_write()` to `/fs/ram3/nbt-aa-native/nav.state`, read by `nbt_cluster` | example of file IPC |

Nothing reads position, heading, raw GNSS data or odometry. Only `driving.speedActual` (CDS) is connected as a speed
source.

### 1.4 Consequence

The iAP2 part is a well-bounded addition to `cp_iap2.c`. The real risk is **the data source**: whether the NBT hands
latitude / longitude out through CDS or MOST/DSI at all is unknown (a `CAR-INPUT` question). So: probe the car first,
implement afterwards.

## 2. Plan

### Phase 0: find the data source (read-only, no change to the production path)

New section `gps-source` in `docs/CAR_INPUTS.md` (format of the other `CAR-INPUT` entries, `%CAR%` commands).

1. **Log CDS candidates.** In `CdsSubscribe::run()` (`aa_entry_plugin.cpp:873`) add handlers for property names that
   BMW's connected apps use (from BimmerGestalt / IDriveConnectKit, **unverified**): `navigation.GPSPosition`,
   `navigation.GPSExtendedInfo`, `navigation.currentPosition`, `driving.odometer`. Extend the `kTripNames` pattern
   (`:846`); only the first value goes to the plugin log, nothing is sent. Check that registering an unknown name does
   not fail or hang.
2. **MOST trace** with the existing `nbt_knob --trace` / `--notify` (`nbt_knob.cpp:3106-3126`) on navigation /
   positioning FBlocks, on a drive with a fix. Read only.
3. **Strings in the head unit's programs**: `grep -l -i -e gps -e nmea -e position /opt/hmi/bin/* /opt/sys/bin/*`
   (as `drive-side-source` in CAR_INPUTS.md); look for a GNSS DSI interface.
4. The result decides: (a) CDS: the plugin writes the file; (b) MOST/DSI: a reader like `nbt_knob`; (c) nothing:
   not feasible, only speed through `driving.speedActual` (no replacement for a fix).

### Phase 1: position to a RAM file

- New `/fs/ram3/nbt-aa-gps`, written atomically (`.new` + `rename`, as `aa_entry_plugin.cpp:862-863`): `lat`, `lon`,
  `alt`, `speed_mps`, `course_deg`, `fix` (0 none, 1, 2, 3), `sats`, `hdop`, `utc`, `stamp_ms`.
- The licence / process boundary stays as it is: the plugin or `nbt_knob` (PolyForm Noncommercial) writes,
  `nbt_carplay` (GPL) reads. No code is shared.
- Handlers must not block (`ref/most/client.hpp:15-24`). GCC 4.4.2: no `__sync`, use a mutex for shared state.

### Phase 2: iAP2 in `cp_iap2.c`

a) **Identification** (`send_identification`, `:233`):
   - add `0xFFFB` (LocationInformation) to `sent[]` and `sent_wireless[]` (`:235`, `:237`);
   - add `0xFFFA` (StartLocationInformation) and `0xFFFC` (StopLocationInformation) to `taken[]` (`:241`) **before**
     the three wireless-only entries (cut off by `- (wl ? 0 : 3)`, `:260`);
   - a location component group (the specification's LocationInformationComponent, parameter number probably 23,
     with identifier, name and the sentence flags) like the route guidance group at `:301-310`;
   - **every message id and parameter number must be checked against Apple's specification, xcertplay or ChairPlay**:
     none of them is documented in this repository. Put it in a group that is dropped when the iPhone rejects the
     identification (like `PHONE_SENT` / `PHONE_TAKEN`, `:69-72`; extend `l->basic`), so that CarPlay still starts.
b) **Receiving**: `case 0xFFFA` in `on_message()` (`:971`): read which sentences are requested, set `l->loc_on`;
   `case 0xFFFC`: clear it. Log both with `say()`.
c) **Sending**: in the `iap2_run` loop (`:1252`, next to `commands(l)`), every 1000 ms while `l->loc_on`,
   `l->started` and the file is younger than 2 s: `csm_send(l, 0xFFFB, ...)`. Only on the link that carries the
   CarPlay session, not on the parallel Bluetooth link.
d) **NMEA as pure functions** in a new header-only `src/carplay/cp_nmea.h` (like `cluster_arrows.hpp`) with
   `src/carplay/test_nmea_host.c` (build line in the file header, as `test_callplan_host.c`):
   - `$GPGGA` (time, `ddmm.mmmm`, fix, satellites, HDOP, altitude), `$GPRMC` (status A / V, speed in knots, course,
     date), `$GPVTG` / `$GPGSV` only when requested; XOR checksum, `*HH\r\n`;
   - tests: checksum, S / W signs, zero padding, no fix, rounding.

## 3. Risks and open questions

- **Source unknown** (the biggest risk, Phase 0). The NBT's receiver may hand positions to its own navigation only;
  the CDS names above are guesses.
- **Specification details** (ids, parameters, which sentences, whether iOS expects dead-reckoning sentences such as
  PASCD) are not in the repository.
- **Identification rejection**: iOS rejects the whole identification for a wrong component (it already happened with
  the phone messages, `:1011`), so the fallback group is mandatory.
- **No fix**: with `fix` 0 or an old file send nothing; the iPhone's own GPS stays the source. Send no invented or
  last-known values. Resume at once when the fix returns.
- **Privacy**: never write coordinates to `say()` or the USB logs (logs go to the stick, `CAR-SAFETY.md`); log
  status and counters only.
- **Threads**: `cp_iap2.c` runs one thread per link, several links at once. Keep state in `struct link`; new globals
  only behind a mutex (as `g_chip`, `:73`). File reads only, non-blocking.
- **Quality**: file age, time base (UTC against the car's clock), units (knots against m/s), course at standstill,
  altitude unknown (leave empty). If the NBT does no dead reckoning there is no gain in tunnels over the iPhone's GPS
  (settle with a test drive).
- **QNX rights**: plugin and `nbt_knob` already have what they need; RAM files only, no new mount or service.
- **Safety**: AGENTS.md: never `/sbin/shutdown` on the head unit; reset through the ZGW. Phases 0 and 1 are read-only.

## 4. Files to touch

- `src/carplay/cp_iap2.c` (identification `:233`, `on_message` `:964`, loop `:1252`)
- `src/carplay/cp_nmea.h`, `src/carplay/test_nmea_host.c` (new)
- `src/idrive/aa_entry_plugin.cpp` (CDS handlers `:846-910`) or `src/android_auto/knob/` (if MOST/DSI)
- `docs/CAR_INPUTS.md` (new `gps-source` section), `docs/CARPLAY.md`, `CHANGELOG.md`

## 5. Verification

1. Host: `gcc -std=gnu99 -Wall -Wextra -Isrc/carplay src/carplay/test_nmea_host.c -o test_nmea`: all checks pass.
2. Phase 0 in the car (parked and driving): plugin log `grep CDS`, `nbt_knob --trace`; record the result in
   `docs/CAR_INPUTS.md`.
3. Phase 2 in the car: `carplay-*.log` shows "identification accepted", `<- fffa`, then `-> fffb` once a second; the
   iPhone's maps use the car's position (flight mode / tunnel comparison).
4. Regression: an identification with the location group is rejected, and CarPlay still starts without it.
5. No fix or an old file: no `fffb` messages.
