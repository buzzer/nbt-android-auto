# Plan: persist QNX findings, merge upstream, design turn-by-turn for NBT + 6WB cluster + HUD

Written 2026-12-20, not yet executed. Context from an SSH session on the owner's own NBT (F11), reviewing QNX 6.5
as a platform and inspecting the live process/library/PCI state.

## Already established (background, not part of the work)
- `upstream/main` (JayJay3071's fork) is 209 commits ahead of this fork's `main`, no file overlap with this fork's
  local SSH-related commits, and a trial merge (`git merge-tree`) produced no conflicts.
- Upstream already has finished turn-by-turn for both the 6WB and 6WA instrument clusters (`nbt_cluster.cpp`,
  `cluster_arrows.hpp`, `cluster_detect.hpp`), plus a 6WA head-up display mirror and a separate F15 HUD variant.
- `docs/CLUSTER-GUIDANCE.md` (upstream) lists the row **"Head-up display with a 6WB" as "Nothing yet"** - exactly
  this car's combination (6WB cluster + a physical HUD) is the open case.

## Step 1: persist this session's QNX findings - done
- `docs/history/QNX-PLATFORM-NOTES-2026-12-20.md`: the dual-GPU finding (Intel Tunnel Creek plus a discrete
  nVidia chip on PCI bus 8), `WalServer` as the actual compositor (not Photon), the `NbtAndroidAuto` plugin
  already loaded live in the HMI process, the QNX 6.5 EOL status, and the `pidin`/`pci -v` commands used, as a
  reference for later sessions.
- Also persisted separately, from the same session: the SSH-key/factory-key/read-only-remount finding in
  `docs/SSH-ACTIVATION.md` (597d134).

## Step 2: merge upstream - done (425bcf3, pushed to origin/main)
- `git fetch upstream && git merge upstream/main` on `main`.
- Host tests run clean afterwards: `test_cluster_arrows_host` (146689 checks), `test_cluster_detect_host` (44),
  `test_cluster_text_host` (42) - all passing.
- Pushed to `origin/main`.

## Step 3: a quick test that already exists in the merged code - do this first
Before any new reverse-engineering: `nbt_cluster.cpp` already has a third, independent layout `kF15Hud` (area
0x01, arrow 0x04/0x05, street 0x0C, unit 0x0D, distance 0x10, bar 0x13), captured from BMW's own navigation
drawing into a real head-up display. `docs/CLUSTER-GUIDANCE.md` ties this exact layout to platform group
**"F15/F11"** - and this car is an F11. Worth trying as-is before building anything new:

```sh
slay nbt_cluster
cd /fs/ram3/nbt-aa-native
LD_LIBRARY_PATH=/opt/sys/lib:/lib:/usr/lib ./nbt_cluster --f15-hud
```
Start a CarPlay/Android Auto route (not BMW's own navigation) and watch the physical HUD. Stop with Ctrl-C, then
relaunch the normal 6WB mode (`./nbt_cluster --6wb &`) or reboot. This mode runs *instead of* the 6WB cluster's
own turn-by-turn for the duration of the test, not alongside it - confirming or ruling this out is the fastest
way to scope the real work in steps 4-5.

**Result (2026-12-20, tried on this car): nothing in the cluster, nothing in the HUD.** Before the test the 6WB
cluster did show arrows; after `--f15-hud` neither display showed anything. The log explains why: every
`[MOST] TX ...` line in it goes to `0101 82/00` - instance 00. `nbt_cluster.cpp` hardcodes `inst = 0` at every
single send site, for the normal 6WB path and for `--f15-hud` alike. Nothing in the merged code has ever
addressed any other instance.

This matches a note already in `docs/CLUSTER-HUDTERMINAL.md` from 2026-11-08, never followed up: "Gerät 0x0101,
FBlock 0x82, Instanz 00 (**es gibt auch 82/02, vermutlich HUD**)" - there is also a 0x82 instance 02, probably the
HUD. `--f15-hud` was very likely the right layout sent to the wrong instance, not a dead end for this car.

## Step 4: probe FBlock 0x82 instance 02 directly, then work out the architecture for 6WB + HUD

**Confirmed (2026-12-20): instance 02 answers.** `0101->2067 82/02 fkt=000 op=C tx=0 var=2/0 tag=103 len=41:
00 32 00 20 22 03 20 62 0e 20 f2 10 21 22 15 21 62 18 21 a2 1b 22 12 26 22 82 29 22 a2 2b 22 c2 47 24 83 00 30
1c 03 c0 a0` - a real FktIDs reply (`op=C`, structured payload), not a timeout or an error. This is almost
certainly the HUD's own logical device, separate from the 6WB cluster's instance 00. The exact function-ID
ranges in that payload are not decoded yet (worth doing before relying on any fkt number, rather than guessing
from the 12-bit-pair description used for instance 00).

**Tooling lesson, worth keeping in mind for any further ad-hoc probe:** `nbt_knob --send ...` **without** `--trace`
starts the full service (telephone/Bluetooth/volume/cluster-list routes all run) - it briefly ran a second,
fully active instance alongside the one `native_service` already supervises, which sent real
`BTDDisconnectAs`/audio-off commands to the car's Bluetooth module. `--trace` disables exactly those routes
(`!trace` guards each one in `nbt_knob.cpp`'s `main()`) and is what the project's own boot script already uses
for passive 0x82 capture - always add it to a manual `--send`, bounded with `--seconds N` so the process exits
on its own.

**FktIDs payload decoded (2026-12-20)**, using `cluster_detect.hpp`'s own algorithm (first value ends the implicit
000..x range, then [start,end] pairs): `000-003, 200-202, 203-206, 20E-20F, 210-212, 215-216, 218-21A, 21B-221,
226-228, 229-22A, 22B-22C, 247-248, 300-301, C03-C0A` (the last range may actually be `C01-C0A`, matching instance
00 exactly - worth re-checking the raw bytes if it matters later). Otherwise **identical** to instance 00's
documented list. `fkt=204` (SetVisibility) is a real, supported function on this instance - the attempt below was
not a shot in the dark.

**Tried (2026-12-20):**
```sh
nbt_knob --trace --filter 82 --seconds 8 --send 0101,82,02,204,6,4,1,0,FFFF,000101 --fifo /fs/ram3/nbt-trace-dummy.fifo
```
Nothing lit up in the HUD. But the trace caught something telling: `0101->2027 82/02 fkt=204 op=D tx=4 var=2/0
tag=39 len=3: 00 01 01` - a ResultAck to a **different** client (`2027`, not our own `2069`), for the exact same
function, sub-instance and payload we sent. Something else (most likely BMW's own navigation/HUD control) was
already actively using this instance in the same window and got acknowledged, while our own identical request
got no reply at all - the same "iDrive navigation has priority, no room for a competing write" behaviour already
documented for instance 00's own cluster drawing. This is actually a good sign: sub-instance `0x0001` and
`fkt=204` are very likely correct, since BMW's own system uses exactly that combination here.

**Clarified (2026-12-20): BMW's own navigation was off; a CarPlay route was started near the end of the first
test.** Two follow-up 60 s passive traces (`nbt_knob --trace --filter 82 --seconds 60 --fifo ...`, no `--send`),
run while CarPlay guidance was active, show **no further FBlock 0x82 traffic at all** - neither instance 00 nor
02. So the single `2027` write seen earlier was a one-off event (plausibly a source-change housekeeping message),
not a continuous native BMW relay of phone turn-by-turn onto the HUD. Also checked: no other file in this repo
touches FBlock 0x82 (`grep -rl "0x82" src/`) - only `nbt_cluster.cpp`, always instance 00. So client `2027` is
definitely external to this project.

**Working hypothesis: sub-instance ownership.** Both the successful write (client `2027`) and our failed one
(client `2069`) addressed the exact same sub-instance `0x0001` with the exact same payload - only the first got
a ResultAck. The most likely HUDTerminal behaviour: a sub-instance is created by whichever client first calls
something like `CreateInstance` (a function name known from the old research, never mapped to a number) and
then belongs to that client; a different client trying to toggle someone else's instance is probably just
ignored. `0x0001` most likely already belongs to a native BMW process, not to us - reusing it was the wrong
move, the same way `nbt_cluster.cpp` picks its own unused instance numbers (0x17, 0x1A, ...) for the 6WB rather
than reusing BMW's.

**Tried (2026-12-20), three different instance numbers, five commands total:** `204` on `0x0001`; `21D`+`204` on
`0x0050`; `204`+`21D`+`204` on `0x0004` (the known F15/F11 HUD draw-buffer number from `kF15Hud`, this time aimed
at the right FBlock instance). Confirmed the physical HUD is on and actively drawing its normal content (speed
etc.) throughout - not a power/retract issue. **Every single one of the five commands got the same mirrored
reply** - always `0101->2027`, always `tag=39`, always `var=2/0`, exactly matching our own payload each time,
regardless of which function or instance we used. That consistency (same tag across completely different
`nbt_knob` processes/device IDs) now looks less like a genuine per-request ResultAck and more like a fixed,
possibly stale internal forwarding/audit path - the device accepts our commands structurally, but we still have
no direct confirmation at our own address, and nothing appeared in the HUD in any of the three tries.

Three guessed instance numbers with no visible result - further blind guessing has diminishing returns. Two
candidate next steps, not mutually exclusive:

1. **Systematic sweep with `C04` (ImageGetSize)** instead of drawing - ask for the size of several small
   candidate instances; a real, screen-mapped area should answer with dimensions (as the 6WB's own areas do),
   an unmapped one presumably errors or stays silent:
   ```sh
   nbt_knob --trace --filter 82 --seconds 10 \
     --send 0101,82,02,C04,6,4,1,0,FFFF,000001 \
     --send 0101,82,02,C04,6,4,1,0,FFFF,000101 \
     --send 0101,82,02,C04,6,4,1,0,FFFF,000401 \
     --send 0101,82,02,C04,6,4,1,0,FFFF,000701 \
     --send 0101,82,02,C04,6,4,1,0,FFFF,000C01 \
     --fifo /fs/ram3/nbt-trace-dummy.fifo
   ```
2. **Reboot the head unit** (ZGW reset only, never `/sbin/shutdown`) for a clean MOST ring resync, in case
   something about repeatedly probing unmapped instances left the HUD controller's own internal state odd -
   unconfirmed mechanism, but cheap to try, ideally followed by step 1 again from a clean state.

**Breakthrough (2026-12-20): the sweep found real, distinct sizes.** All five `C04` queries answered (format
`[inst16][w16][h16]`, 6 bytes):

| Instance | Size (w x h) | Guess |
|---|---|---|
| 0x0000 | 0 x 0 | not a real area |
| 0x0001 | 285 x 185 | likely the overall gate area |
| 0x0004 | 33 x 22 | small - a text/sign field |
| 0x0007 | **116 x 116** | square - a strong arrow-area candidate |
| 0x000C | 102 x 25 | wide/flat - matches "street" in the known 6WA-HUD layouts (0x0C is "street" there too) |

This also explains the earlier `0x0004` miss: our test square's coordinates (10,10)-(40,40) are larger than that
instance's real 33x22 size, so it was clipped away entirely.

**Also confirmed the same session: BMW's own navigation does show an arrow in this car's HUD** (started right
after the sweep, for comparison) - the hardware/display path works; this is purely an addressing problem on our
side.

**Next test**, targeting the confirmed square instance instead of a guess:
```sh
nbt_knob --trace --filter 82 --seconds 8 \
  --send 0101,82,02,204,6,4,1,0,FFFF,000101 \
  --send 0101,82,02,21D,6,4,1,0,FFFF,000700010204000A000A000A0028002800280028000A \
  --send 0101,82,02,204,6,4,1,0,FFFF,000701 \
  --fifo /fs/ram3/nbt-trace-dummy.fifo
```

**`0x0007` test: no result either** (draw + `20E` buffer swap 0x08/0x07) - same mirrored-echo pattern, nothing in
the HUD.

## BMW's own native traffic captured (2026-12-20) - the real sequence, finally

A passive trace while BMW's own navigation was actually drawing (not after, as in the first, mistimed attempt)
caught the genuine sequence on **82/02**, triggered right after an Android Auto key press:
```
204 [0x17][00]                                         hide the master area
210 [0x1A][empty] [0x1B][empty] [0x1C][empty]          clear street/distance/unit text
220 0x18 0x19 0x1D 0x1E 0x1F 0x20 0x21 0x22 0x23 0x24   clear every drawing instance
21D [0x1F] type=03 (filled), 9 points (x~0x2A-0x77, y~0x33-0x6A)   the actual maneuver polygon
20E [0x1E][0x1D]  /  220 [0x1E]                         swap + clear one buffer pair
20E [0x20][0x1F]  /  220 [0x20]                         swap the just-drawn 0x1F to the front, clear the back
204 [0x22][00] / 220 [0x22]   204 [0x21][00] / 220 [0x21]   20E [0x24][0x23] / 220 [0x24]   clear the rest
204 [0x17][01]                                          show the master area
C07 [0x17][0x17][01]
204 [0x17][01]
```
**This uses exactly the 6WB's own instance-00 numbering (0x17 master area, 0x1F junction plane, 0x1A-0x1C text,
0x18/0x19 sign, 0x1D-0x24 double-buffer pairs) - instance 02 is not a separate low-number scheme as guessed
earlier, it mirrors instance 00's whole addressing convention.** This also explains every earlier miss: we had
been toggling `0x0001`/`0x0007`, not the real master area `0x17`.

**Replayed this exact sequence ourselves, twice** - first with our own small test square in 0x1F, then with a
square using BMW's own coordinate range (x 50-90, y 60-100, matching their polygon's actual bounding box) -
`21D` into 0x1F, `20E` swap 0x20/0x1F, `204` show 0x17. **Both times: structurally accepted (same mirrored echo
to 2027, our own payload reflected back), nothing visible in the HUD either time.**

## Current status: addressing is very likely right, something else is missing

We now know the real device (82/02), the real master area (0x17) and the real drawing instance (0x1F) - and an
exact byte-for-byte replay of BMW's own captured sequence still shows nothing. The most likely remaining
explanation: a sub-instance like `0x1F` may need to be **claimed by a session-establishing call first**
(one of the still-unmapped function names from the old research: `CreateInstance`, `GetInstanceId`,
`TerminalInterface`) before a *different* client's writes to it take real effect - the "2027" echo plausibly
only confirms the message was accepted syntactically, not that a valid rendering session exists for our client.
BMW's own process likely did this once at NBT boot, outside any capture window we've taken so far.

Two candidate next steps, better suited to a fresh session than more ad-hoc `--send` guesses:

1. **Capture the boot-time handshake.** The project already has `$P/trace-most`, a flag that makes `boot.sh` run
   a 4-minute `nbt_knob --trace --filter 82` capture from NBT start. A fresh reboot with this flag set would show
   what BMW's native process sends when it first sets up 82/02 - the one part of the sequence never captured yet.
2. **Try `C00` (`TerminalInterface`) first**, a still-untested, presumably harmless function, as a possible
   session/identify step before any draw attempt.

**`C00` tried (2026-12-20):** `fkt=C00 op=1 tx=0` (a plain Get, no data) got a genuine **Error** (`op=F`, error
code `03 00 00`, meaning not documented) - rejected, not a session handshake this way. Worth retrying with a
different `opType`/parameters later, but not solved today.

**Notable side finding:** this error reply went **directly back to our own device** (not to `2027`), unlike every
`204`/`21D`/`20E` ResultAck (`op=D`), which always went to `2027`. That supports the idea that `2027` is a fixed
success-notification address for this function group on FBlock 0x82 (real errors go to the actual caller, "accepted"
results get mirrored to `2027` regardless of sender) - consistent with our draws being syntactically accepted
but not actually rendered for want of a real session, rather than being outright rejected.

**Paused here for today.** Next session: the boot-time `$P/trace-most` capture (candidate 1 above) is the
planned next step.

- Once a sub-instance can be made to actually render from an external client: capture a drive in this car (6WB
  cluster + HUD, BMW's own navigation guiding, confirmed working) with `nbt_knob --trace --filter 82` for the
  full function sequence including text/lanes/sign - following the same approach `CLUSTER-HUDTERMINAL.md` already
  used for the 6WB itself.

## Plan change (2026-12-21): no boot capture, adopt upstream's HUD path

**Upstream already draws on the 6WB HUD.** `valinet/nbt-aacp` branch `test/next` has a working 6WB HUD mirror
(`hud.on`, default line `0101 02 0`), and `ghreyy59` confirmed in discussion #177 that it draws on an F10 and a few F11s
with no `CreateInstance` or session step - only the client's own registered commands (C04 size probes on 0x17, 0x18,
0x19, 0x1D, 0x1F, 0x21, 0x23, 0x35; then 204/220 on 0x1F and 0x23, C07 layout, 21B + 21D filled polygons into 0x1F,
texts with 210; a refused 218 is normal). Reference sizes: 0x17 = 292x185, 0x1F = 176x116, 0x23 = 208x32.

**The boot capture is dropped.** It was already run on 2026-11-08 and held no 82 entries (the flag starts after
`boot.sh`, too late), and the session theory it served is contradicted by upstream.

**Two differences from our failed tests, to check first:**
- Transmission type: upstream sends HUD commands with tx 0 and notes the HUD may not answer on tx 4. All our `--send`
  tests used `6,4` (field order: dst,fblock,inst,fkt,opType,txType,varTag,varVal,hdr,data).
- HUD power: `C01` of 82/02 carries a status word with bit 0x4000 set when the HUD is switched on by its button
  (0x5C79 on, 0x1C79 off). The HUD may simply have been off during our tests (unverified).

**New steps:**
1. Read-only checks in the stationary car, HUD switched on and off by its button:
   ```sh
   nbt_knob --trace --filter 82 --seconds 6 --send 0101,82,02,C01,1,0,1,0,FFFF --fifo /fs/ram3/nbt-trace-dummy.fifo
   nbt_knob --trace --filter 82 --seconds 6 --send 0101,82,02,C04,1,0,1,0,FFFF,001F --fifo /fs/ram3/nbt-trace-dummy.fifo
   ```
   (Get = opType 1, tx 0; compare the C04 answers with the reference sizes. If the Get is not answered, retry with the
   `6,0` variant used by the earlier sweep but tx 0.)
2. Replay BMW's captured sequence with tx 0 and the HUD on.
3. Port the HUD parts of `valinet/test/next` `nbt_cluster.cpp` (`hud.on`, size probes, C01 state word, HUD geometry).
   The remote `valinet` is added locally; our `nbt_cluster.cpp` differs by ~2000 lines, so port selectively and run the
   host tests (`test_cluster_*_host.cpp`).
4. Test in the car with a phone route, save logs, compare the `[hud]` size answers with the reference above.
5. Report back on discussion #177, update PR #235 / issue #234, and update `CLUSTER-GUIDANCE.md` once it works.

Head-unit reset stays ZGW-only; never `/sbin/shutdown`.

## Result (2026-12-21): the HUD draws

With the HUD switched on by its button (`C01` of 82/02 answered `7c 78`, bit 0x4000 set) the sequence below produced
a visible, wide up arrow in the HUD of the F11. All eleven commands were `op=6`, **tx 0**, var 1/0, hdr FFFF, to
`0101` 82/02, in this order: `204 0017 00`; `220` on 0x18, 0x19, 0x1D, 0x1E, 0x1F, 0x20; `21D` into 0x1F (inst 001F,
item 0080, type 03 filled, 7 points: (88,10) (130,60) (105,60) (105,105) (71,105) (71,60) (46,60)); `20E 0020 001F`;
`220 0020`; `204 0017 01`. Hidden again with `204 0017 00`.

Also measured the same day: `C04` ImageGetSize works only as opType 6 with `[inst16][01]` (the plain Get, opType 1,
answers `op=F 04 00 00`); sizes 0x17 = 292x185, 0x1F = 176x116, 0x23 = 208x32, identical to the F10 reference in
discussion #177. Every answer (`op=D`, tx 4) goes to 0x202F, not to our own device.

**tx 4 also draws, about 3 s late (timed run, 2026-12-21 10:53, HUD on, user watching).** Sent with tx 4 the ten
commands before the last were acknowledged within 4 ms of each other and the final `204 0017 01` 3.1 s after them,
which is the control channel's batching (upstream: tx 4 answers up to 3.3 s late). With tx 0 the same eleven commands
were acknowledged one by one every ~0.3 s. The user saw the arrow and reported it "10 s ago" in a message whose exact
arrival time was not logged, so the delay is only bounded (seconds, not tens of seconds), not measured to the second.
The earlier "no arrow" report (first tx 4 run, user not yet at the car, then a second run) is explained by looking
at the wrong moment and by the arrow staying up until the delayed hide command.

Conclusion: the HUD must be switched on (`C01` bit 0x4000); tx 0 is preferable for latency, tx 4 works but batches.
The earlier failed replays were most likely made with the HUD switched off (not queried then; unverified). The port uses
tx 0.

## Step 5: implementation
- A new profile in `cluster_arrows.hpp` / `nbt_cluster.cpp` for "6WB with a HUD" that drives the instances found
  above, following the same pattern as `hud-6wa` (configurable scale/centre).
- Add detection in `cluster_detect.hpp`, or make it an opt-in option file (e.g. `cluster-hud-6wb`), following
  `cluster-6wa` / `cluster-6wb` / `hud-6wa`.
- Reuse the existing shape/box-fitting code instead of writing new drawing logic.

## Step 6: test and roll out
- Bench test first, then a drive in this car.
- Update `docs/CLUSTER-GUIDANCE.md` (the "Nothing yet" row).
- Prepare it as a pull request against `valinet/nbt-aacp`, following the pattern of the existing PRs (#10, #53),
  if this is to be offered upstream.

## Community contributions posted today (2026-12-20)

- **Discussion**: [valinet/nbt-aacp#177](https://github.com/valinet/nbt-aacp/discussions/177) - the full
  write-up of this investigation (device address, instance numbers, BMW's captured sequence, what doesn't work
  yet), so anyone else with a 6WB + physical HUD car can pick it up or compare notes.
- **Compatibility report**: [JayJay3071/nbt-android-auto#234](https://github.com/JayJay3071/nbt-android-auto/issues/234) -
  this car (F11 530d xDrive 2014, NBT_O16255A), confirming cluster turn-by-turn works and noting the physical
  HUD gap, with a link back to the discussion above.
- **Docs PR**: [JayJay3071/nbt-android-auto#235](https://github.com/JayJay3071/nbt-android-auto/pull/235) -
  adds F11 to the 6WB cluster's "Driven in" column in `CLUSTER-GUIDANCE.md`, and points the "Head-up display
  with a 6WB: Nothing yet" row at the discussion above.

These three are upstream contributions (the actual, not-yet-working code stays only in this fork's plan/notes
for now, per the "what doesn't work yet" section). This session's own copy of `CLUSTER-GUIDANCE.md` is not
edited directly - the PR branch carries that change, kept separate from `main` until it's merged upstream.

## Status and next steps (2026-12-23): test valinet's ready-made build first

**Decision:** test valinet's `next` build in the free slot B before doing any more work on this fork's own `hud.on` port
(`9ebcd00`, `9b08736`, `5ac69ed`), which has never been built or run in the car. `next` finds the 6WB HUD by itself and
draws arrow, street, distance, bar and lanes; its docs list F10 and F11 as driven. No merge or QNX build is needed.

**Build:** 135, `96187d78` (branch `next`, 2026-12-22, Actions run `51152746237`), a development build, not a release.
Builds 136 and 137 list no further 6WB HUD change but touch the loader, boot script and installer (`3e429a15`).

**Done:** installer downloaded, archive checksum verified, not run yet. It is in the Windows `Downloads` folder:
`NBT-AndroidAuto-Installer-135-96187d78\NBT-AndroidAuto-Installer-135-96187d78.exe`, SHA-256
`6f1e6cedb3845098d9c6dd910bb6efc866e8aa1e8fdda72f67b1e66061fee249`.

**Car, as last checked on 2026-12-21:** slot A = 2026.12.14 (proven, running), slot B empty, SSH on port 31 with the USB
stick plugged in.

**Next steps:**

- [ ] Install (parked, charger on, ENET cable and SSH stick in): host `169.254.199.99`, port `31`. Save diagnostic logs
      first, then choose **slot B**, **Install / Update**, **Reboot head unit** in the installer. Never `/sbin/shutdown`.
- [ ] Let it run for at least 2 minutes without a manual reset. Settings > System > About must show slot B, `96187d78`.
- [ ] Parked test: HUD on, BMW navigation off, CarPlay route in Apple Maps or Google Maps (not Waze). Do not create
      `hud.on`. Take photos and save the logs while the route runs, before any reboot (the cluster log is in RAM only).
- [ ] If that works, a short drive: a turn, a roundabout, lanes, the end of the route. Save the logs again.
- [ ] Evaluate `nbt-cluster.log`: `detected 6WB`, `82/02 answers: mirror ON`, `state word C01 ... HUD on`,
      `HUD plane 0x1F: 176 x 116`, and few or no errors in the `[hud] last minute` lines.
- [ ] Works: drop the own port and adopt valinet's version, report on discussion #177, update `CLUSTER-GUIDANCE.md`.
      Does not work: compare the log with the hand-sent sequence of 2026-12-21 above, then report to valinet.

**Way back:** Settings > System > About > **Reboot and use slot A**. Both slots share the loader and the settings, so slot A
then runs with the newer loader. If iDrive is unusable: a FAT32 stick with `disable_aacp.txt`, then a reset through the
ZGW (upstream says the stick has not been tried in a car).

**Also open:** PR #235 is reduced to the single F11 line and waits for JayJay's answer (none as of 2026-12-23 18:16 UTC).

### Update 2026-12-25: install release 150 instead of build 135

valinet published release `2026.12.24.150-31509936` (branch `main`); it contains build 135. The checklist above stays
valid with these differences:

- Installer: Windows `Downloads` folder, `NBT-AndroidAuto-Installer-150-31509936`, SHA-256
  `387994409ac78028f8202aa4a3d19837cba90d37a0627e0fe2cfc5ab157283e6` (checked against the release's `SHA256SUMS.txt`).
- About must show slot B, `2026.12.24.150-31509936`.
- Tick the phone once (hold BACK, OPTION, Settings > Connections), then leave the ignition on for 2 minutes.
- Leave **Install with SRM** unticked. Do **not** click Uninstall: it removes both slots.

**Installed 2026-12-25:** slot B runs `2026.12.24.150-31509936` and is proven (2 minutes). `nbt-cluster.log`: forced
6WB, `82/02 answers: mirror ON`, HUD plane 0x1F 176 x 116, one `0C 01` error at the start. No route run yet, so the
parked HUD test is still open.

## Result (2026-12-25): valinet's release 150 works on this car

Parked route with the HUD on: the guidance shows in the HUD (seen by the owner). `nbt-cluster.log`: `state word C01 =
7C78: HUD on`, `[cluster] show (6WB navigation active)`, 40 answers and 0 errors from the HUD terminal in that minute.
Copy of the log: `%USERPROFILE%\Desktop\BMW_NBT\nbt-cluster-hud-test-20261225.log`. A drive (turns, roundabout,
lanes, end of route) has not been done yet.

**Car now:** slot B = `2026.12.24.150-31509936` (running), slot A = 2026.12.14 (fallback). Files `cluster-6wb` and
`car-gps-on` are set. 1 GB RAM (`pidin info`, `pidin syspage=asinfo`).

**SSH:** port 31 (`ssh nbt`), key login is refused, root password in `local/password.txt` (not committed).

**QNX 6.5 build inputs** (complete; the checklist passes with Windows Python, not from WSL): `local/hmi-libs/` from the
car's `/fs/sda0/opt/hmi/lib/`, `local/pem/` from the release payload `payload/slot/`, `C:\QNX650` and its license.

**Do not use** "Uninstall" or "Install with SRM" on this car, see `docs/SSH-ACTIVATION.md`.

**Open:**

- [ ] Test drive, then save the logs.
- [x] Car GPS active after the reboot (2026-12-25 09:20): GPS, speed, gear, yaw rate and wheel counters (front and
      rear) are there; the iPhone asked for the position and gets GGA, RMC, PASCD and PAGCD. `dr: calibrating 0%`.
- [ ] Dead reckoning: check the learning after a drive (menu Advanced > "Dead reckoning" or
      `/fs/ram3/nbt-aa-location-status`).
- [x] Test phone: iPhone 12 Pro (latest iOS), Google Maps, USB cable; added to valinet#295.
- [ ] Decide whether to drop this fork's own `hud.on` port and merge valinet's version.
- [x] Upstream, posted 2026-12-25: uninstall deletes a foreign `srm.cfg`
      ([valinet#294](https://github.com/valinet/nbt-aacp/discussions/294)), compatibility report
      ([valinet#295](https://github.com/valinet/nbt-aacp/discussions/295)). PR JayJay3071/nbt-android-auto#235 is still
      open.
