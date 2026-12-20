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

## Step 1: persist this session's QNX findings
- New file `docs/history/QNX-PLATFORM-NOTES-2026-12-20.md`: the dual-GPU finding (Intel Tunnel Creek plus a
  discrete nVidia chip on PCI bus 8), `WalServer` as the actual compositor (not Photon), the `NbtAndroidAuto`
  plugin already loaded live in the HMI process, the QNX 6.5 EOL status, and the `pidin`/`pci -v` commands used,
  as a reference for later sessions.
- A short pointer to it from `docs/DEVELOPMENT.md` or `FORK-CHANGES.md`, wherever it fits best there.
- Commit separate from the steps below.

## Step 2: merge upstream
- `git fetch upstream && git merge upstream/main` on `main`.
- Run the build/host tests afterwards (`test_cluster_arrows_host`, the CarPlay host tests) before pushing.
- Push to `origin/main`.

## Step 3: work out the architecture for 6WB + HUD
- Check whether the 6WB cluster and the physical HUD run as separate instances on the same MOST device/FBlock
  (0x0101 / 0x82 "HUDTerminal") - the most likely case, following the existing 6WA pattern (buffers 0x07/0x08 for
  the arrow, 0x0C/0x10/0x0D for text) - or on a separate MOST node.
- Capture a drive in this car (6WB cluster + HUD, BMW's own navigation guiding) with the existing
  `nbt_knob --trace --filter 82` method, to find the real instance IDs and function sequence for the HUD part -
  following the same approach `CLUSTER-HUDTERMINAL.md` already used for the 6WB itself.

## Step 4: implementation
- A new profile in `cluster_arrows.hpp` / `nbt_cluster.cpp` for "6WB with a HUD" that drives the instances found
  above, following the same pattern as `hud-6wa` (configurable scale/centre).
- Add detection in `cluster_detect.hpp`, or make it an opt-in option file (e.g. `cluster-hud-6wb`), following
  `cluster-6wa` / `cluster-6wb` / `hud-6wa`.
- Reuse the existing shape/box-fitting code instead of writing new drawing logic.

## Step 5: test and roll out
- Bench test first, then a drive in this car.
- Update `docs/CLUSTER-GUIDANCE.md` (the "Nothing yet" row).
- Prepare it as a pull request against `valinet/nbt-aacp`, following the pattern of the existing PRs (#10, #53),
  if this is to be offered upstream.
