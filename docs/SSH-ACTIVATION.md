# Enabling SSH root on the original HU_NBT

Status note and working plan for unlocking SSH root on an **original BMW NBT** (QNX 6.5, x86), the prerequisite for the
installer in `installer/`. The installer itself does **not** unlock SSH; it only needs an already working
`ssh root@<nbt-ip>`.

Target car for this note: **BMW F11, 2014, original HU_NBT, HU software from 2022** (a late I-Stufe). "NBT NEXT" here
means the **NEXT navigation map generation**, not NBT Evo — the hardware is still the original HU_NBT, which this
project supports. NBT Evo / HU_MGU are a different platform and are out of scope.

## Verify the unit first (E-Sys)

Read the vehicle SVT and confirm the head-unit ECU is **`HU_NBT`** (not `HU_NBT2` / `HU_MGU`). Back up the FA and the
HU coding (CAFD/NCD) before touching anything, so the unit can be recoded if a step disturbs it.

## Transport facts (already implemented in this repo)

Diagnostics to the NBT run over **HSFZ**, not DoIP 13400:

- **Discovery:** UDP broadcast to port **6811**, 6-byte identification payload `00 00 00 00 00 11`. The gateway (ZGW)
  answers from its own address with `DIAGADR…BMWMAC…BMWVIN…`.
- **Diagnostics:** TCP to port **6801** on the gateway. Frame = `u32 length` (big endian) + `u16 control` + payload;
  control `0x0001` = request, `0x0002` = the gateway's ack. UDS payload = `[tester 0xF4][target][uds…]`. The head unit
  is ECU **`0x63`**.

Reference implementation: `src/idrive/reboot/nbt_reset.c` (C, sends UDS `11 01` hardReset) and the discovery in
`installer/nbt_aa_installer.py` (`find_gateway`). A non-destructive probe that reuses this framing is
`scripts/nbt_ssh_probe.py` (see below).

Default SSH state on a stock unit: **ports 22 and 31 are closed** (confirmed on the F11 in issue #49).

## Methods evaluated

### A. FeatureInstaller (paid) — the developer's method
Sends UDS codes over ENET and brings the **SecurityAccess key** the original NBT needs. Expect **several attempts**,
and the last step often reports an **error even when SSH is actually enabled** — test the connection before assuming
failure. A cheaper equivalent surfaced in issue #49: **flashxcode**, reported as ~$21 for an NBT SSH code.

### B. Tool32 job `steuern_ssh_aktivieren` — likely unavailable on this firmware
On older NBT levels, Tool32 exposes `status_ssh` / `steuern_ssh_aktivieren` / `steuern_ssh_deaktivieren` in the HU
SGBD, and SSH is closed again with `steuern_routine` + argument `TELNET_ZUGANG_AUS`. **But** on the 2022-era firmware
of this exact car, issue #49 reports that **no dedicated SSH job exists in `_DEV_UDS.prg`**. So this route probably
does not work here. Still worth a zero-risk check: load the HU PRG and run `status_ssh` / list the jobs before writing
anything. Step-by-step: [SSH-TOOL32.md](SSH-TOOL32.md).

### C. USB BIN method (HU Tool 2.6) — free, most promising lead
Issue #49 author generated `UPD01234.bin` with **HU Tool 2.6** on a FAT32/MBR stick, which iDrive recognizes. The menu
software update says *"Operation currently not available"* — but a commenter reports the actual trick:

> **Leave the flash drive in the NBT and reboot with it inserted; this opens port 31.**

Port 31 is the relevant SSH/debug port here (not 22). **Not yet verified by us** — this is the top free candidate to
try, together with the ZGW reset (never `shutdown`).

### D. Custom HSFZ/UDS script — blocked on the SecurityAccess key
The transport is fully understood (section above) and easy to script in Python. The blocker is the **SecurityAccess
(UDS `27`) seed/key** that gates the write/routine which flips SSH on. For **NBT Evo** this is public (tools send
`FD2E → FD2F → FDAC`, or write `2E F15A`); for the **original NBT** the seed/key and the exact DID/routine are not
publicly documented, which is why FeatureInstaller (which ships the key) remains the common path. A non-destructive
reconnaissance script is still useful and safe — see `scripts/nbt_ssh_probe.py`.

### E. Serial console (UART) on the Jacinto board — invasive fallback
Open the case, attach a USB-serial adapter to the debug UART, set the debug/SSH flag from the shell. Independent of
diagnostic security but requires disassembly (warranty, risk). Only if A–C fail.

### F. E-Sys / FDL — not applicable for the unlock itself
E-Sys has no SSH-enable job; FDL only changes NCD parameters, not sshd. E-Sys is used here only for the coding
backup/restore and as a recode fallback.

## Recommended order for this car

1. **Zero-risk recon first:** run `scripts/nbt_ssh_probe.py` — HSFZ discovery, a TesterPresent to ECU `0x63`, and a
   TCP scan of ports 22 / 23 / 31 on the NBT. Establishes the baseline and proves the diag channel.
2. **Check Tool32** `status_ssh` and the HU job list (method B) — step-by-step in [SSH-TOOL32.md](SSH-TOOL32.md). If a
   working SSH job exists, done — free.
3. **Try the USB BIN method** (method C): HU Tool 2.6 → `UPD…bin` on FAT32/MBR → reboot NBT with the stick inserted →
   re-run the probe; watch for port 31 opening.
4. If both fail: **FeatureInstaller / flashxcode** (method A), or the UART route (method E).

Track the upstream discussion in
[JayJay3071/nbt-android-auto#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) — same car and firmware.

## Issue #49 summary (upstream, same setup)

- Car: F11 530d xDrive 2014 LCI, original NBT, `NBT_O16255A`, BTLD/SWFL `003.013.001`, I-Step `F010-19-03-509`.
- ENET + Tool32 work; SSH ports 22 and 31 closed; HU Tool 2.6 made `UPD01234.bin`; FAT32/MBR USB recognized; menu
  update says "Operation currently not available"; **no SSH job found in `_DEV_UDS.prg`**.
- Comments: pay ~$21 at flashxcode then use the tool (worked for one user); **reboot with the USB stick inserted to
  open port 31**; an unrelated HiCar request.

## Safety

Once root is available: **never run `/sbin/shutdown` on the NBT** — it causes a boot lock that only a battery
disconnect clears (`AGENTS.md`). Reboot via the ZGW reset (`src/idrive/reboot/README.md`).
