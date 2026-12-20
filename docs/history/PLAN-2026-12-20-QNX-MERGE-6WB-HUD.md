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

## Step 1: persist this session's QNX findings - done (f9ed71c precursor, see below)
- New file `docs/history/QNX-PLATFORM-NOTES-2026-12-20.md`: the dual-GPU finding (Intel Tunnel Creek plus a
  discrete nVidia chip on PCI bus 8), `WalServer` as the actual compositor (not Photon), the `NbtAndroidAuto`
  plugin already loaded live in the HMI process, the QNX 6.5 EOL status, and the `pidin`/`pci -v` commands used,
  as a reference for later sessions.
- A short pointer to it from `docs/DEVELOPMENT.md` or `FORK-CHANGES.md`, wherever it fits best there.
- Commit separate from the steps below.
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

- If this (or a further-adjusted coordinate set within 0x0007) lights the HUD up: capture a drive in this car
  (6WB cluster + HUD, BMW's own navigation guiding, which is now confirmed to work) with
  `nbt_knob --trace --filter 82` to find the real function sequence for the HUD part - following the same
  approach `CLUSTER-HUDTERMINAL.md` already used for the 6WB itself.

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
