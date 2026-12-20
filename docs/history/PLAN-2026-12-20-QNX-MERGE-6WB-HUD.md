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
- Immediate next test, the same FktIDs probe `nbt_cluster.cpp`'s `detectCluster()` already does for instance 00,
  but aimed at instance 02:
  ```sh
  nbt_knob --send 0101,82,02,000,1,0,1,0,FFFF,
  ```
  An answer (an FktIDs list, like instance 00 gives) confirms instance 02 is a real, addressable device - the
  next step then is trying a `204`/`21D` there, as `CLUSTER-HUDTERMINAL.md` describes for the 6WB itself. No
  answer means either the instance number is still wrong, or the HUD sits behind a different `dst` than `0101`
  entirely.
- If instance 02 does answer: capture a drive in this car (6WB cluster + HUD, BMW's own navigation guiding) with
  the existing `nbt_knob --trace --filter 82` method, to find the real function sequence for the HUD part -
  following the same approach `CLUSTER-HUDTERMINAL.md` already used for the 6WB itself.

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
