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

Default SSH state on a stock unit: **ports 22 and 31 are closed** (confirmed on the F11 in issue #49). After the
HU Tool USB method, SSH comes up on **port 31**, and the SSH server is `OpenSSH_5.2 QNX_Secure_Shell` (issue #58) —
so legacy `HostKeyAlgorithms=+ssh-rsa` / `MACs=+hmac-sha1` and `ssh -p 31` are required.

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

### C. USB BIN method (HU Tool 2.6) — free, VERIFIED on the same car
Generate `UPD01234.bin` with **HU Tool 2.6** (Patching → NBT-SSH), put it on a **FAT32/MBR** stick, insert it in the
armrest USB port, run the menu software update (expect *"Operation currently not available"*), then either leave the
stick in over a sleep cycle or reboot with it inserted. Result on the matching F11 (issue #58): **port 31 opens**
(port 22 stays closed), root login works. Step-by-step: [SSH-HU-TOOL.md](SSH-HU-TOOL.md).

Important: SSH then lives on **port 31**, not 22 — use `ssh -p 31 …`, and the installer's custom-SSH-port option.
Warning: cracked HU Tool builds have reportedly bricked head units and one mirror carried malware — verify the tool
before use. This is the top free candidate for this firmware.

### D. Custom HSFZ/UDS script — blocked on the SecurityAccess key
The transport is fully understood (section above) and easy to script in Python. The blocker is the **SecurityAccess
(UDS `27`) seed/key** that gates the write/routine which flips SSH on. For **NBT Evo** this is public (tools send
`FD2E → FD2F → FDAC`, or write `2E F15A`); for the **original NBT** the seed/key and the exact DID/routine are not
publicly documented, which is why FeatureInstaller (which ships the key) remains the common path. A non-destructive
reconnaissance script is still useful and safe — see `scripts/nbt_ssh_probe.py`.

**Research (2026-12-08): is the key feasibly recoverable by reverse-engineering, for someone who already owns
ISTA/E-Sys and PSdZData?**

No public leak of the original NBT's SecurityAccess algorithm was found in three independent sources checked:

- `Xayanix/nbt-evo-ssh-unlocker` (GitHub) has a working key, but only for **NBT Evo, BTLD family 007.xxx, Level 3**
  (`27 11`/`27 12`, an RSA-1024 "BMWSigVerify" signature over `MD5([UserID][Controller][seed])`). The author
  explicitly refuses to support even the closely related `001_05x` family ("can brick unit"), and two open issues
  asking "Will it work with NBT?" are unanswered. No evidence it extends to the original HU_NBT or to Level 5.
- This project's sibling, `JoeeDeveloper/OpenNBT` (issue #9), hit the identical wall: "No SecurityAccess seed-key
  algorithm for the owner's ECUs" is listed as an accepted, unresolved gap from the start; their `uds_write.py`
  ships `security_access()` only as a generic UDS 0x27 request/response scaffold that hard-refuses without a
  caller-supplied key function.
- KeenLab's (Tencent) year-long professional assessment of the original NBT (~10 researchers, Jan 2017 - Feb 2018)
  reached root entirely through *other* vulnerabilities (a USB-auto-trust bug, unsigned content accepted by the
  software-update loader, a code-signing bypass in the gateway's diagnostic protocol, a Bluetooth stack bug, a
  GSM MITM into the in-vehicle browser) — the UDS SecurityAccess seed/key mechanism is **never mentioned** in their
  report at all, suggesting even that team did not consider it a productive target.

**What does change the picture: already owning ISTA/E-Sys and PSdZData removes the hardest part of attempting this**
— sourcing BMW's own flash-tool data, which is itself a grey-market/trust question like HU Tool. The Evo key above
was "pre-unwrapped from PSdZData" per the tool's own source comment, i.e. extracted from BMW's own programming
service data, not derived from scratch. With PSdZData and ISTA-P/E-Sys already at hand, a plausible lower-risk path
is:

1. Look for a native component inside ISTA-P/PSdZData (e.g. in the PSdZ programming service / Rheingold core
   libraries) that computes SecurityAccess for the ECU family covering `HU_NBT`, identified via this car's known
   BTLD/SWFL (`NBT_O16255A`, `003.013.001` — see the "Issue #49 summary" below), and statically reverse-engineer it
   (Ghidra/IDA) — pure offline analysis, no live traffic to the car needed for this step.
2. Use E-Sys's own trace/logging during a legitimate coding session (e.g. the Phase 0 backup read) to capture real
   UDS traffic on this car, to validate any candidate algorithm against an actual seed/key pair, if ordinary coding
   happens to exercise SecurityAccess at all.

Two open unknowns this doesn't resolve: (a) whether the level needed for an SSH/engineering-debug routine is
computed **locally** in ISTA/PSdZ at all, or requires an **online round-trip to BMW's backend** for such a sensitive
level (a plausible reason it would *not* be in PSdZData); (b) whether the Evo tool's Level-3 scheme has any relation
to the original NBT's (likely higher) security level — no evidence either way.

**Revised effort estimate:** with the acquisition problem removed, this moves from "KeenLab-grade, 13 months,
~10 researchers, hardware exploitation" down to **plausibly days to a few weeks of static binary analysis**, for
someone comfortable reverse-engineering native Windows binaries — contingent on the key actually being present
locally and findable, which is unverified. Not attempted as part of this review; a concrete, zero-risk first step
would be searching the existing ISTA-P/PSdZData installation for security/seed/key-related components near the NBT
ECU definitions, and/or an E-Sys trace capture during routine coding.

**That first step was done (2026-12-08), on this car's own `C:\EC-APPS\ISTA\` install — result: wrong lock found,
right lock located but opaque.**

- `PSdZ/bin/psdz/psdz-core.jar` has a full security package in plain Java bytecode (no native DLL at all):
  `com.bmw.psdz.security.impl.{FzgSCrypto,FzgSLogic,BasicCrypto}`, a `Seed` data class, and
  `SecureEcuModeAndSfaJobsBF`/`SecureEcuModeAndSfaBAImpl`. Promising names, but the actual methods
  (`signChallengeMSM`, `getFZGsecCert`, `verifyVCMData`, `updateTransportKeyList`, a referenced `sec_transkeys.xml`)
  identify this as BMW's **Secure Feature Activation (SFA)** — the certificate/PKI system (RSA, X.509, AES) behind
  **FSC/NCD feature-unlock codes** — not the classic UDS SecurityAccess (0x27) seed/key challenge that gates a
  diagnostic routine like an SSH-enable. Wrong lock: useful to know it's there and fully Java-decompilable, but not
  what method D needs.
  - **This incidentally resolves the Bimmerfest contradiction in [SSH-HU-TOOL.md](SSH-HU-TOOL.md):**
    `shawnsheridan`'s claim that HU Tool's `.bin` "patches FSC Certificates, not enables SSH" lines up exactly with
    SFA being the system HU Tool most plausibly touches — both sides of that forum disagreement were likely talking
    about different BMW security subsystems without realizing it.
- `Ecu/nbt.prg` — the original HU_NBT's own EDIABAS SGBD (the same file loaded in Tool32 for this car's Phase 2
  test) — **is present** in this install. In classic EDIABAS architecture, an ECU's UDS SecurityAccess seed/key
  logic for its own jobs is compiled **into the SGBD itself**, not a separate library, which is consistent with
  Phase 2's finding of no visible SSH/telnet job: `nbt.prg` is opaque **BEST/2 bytecode** (`file` reports plain
  "data"; `strings` shows nothing readable, no job names at all). `Ediabas/BIN/` holds only the generic EDIABAS
  engine and transport DLLs (`api32.dll`, `ebas32.dll`, `XEnet32.dll`, ...) — no dedicated security component there
  either. Opening `nbt.prg` would need a dedicated EDIABAS BEST/2 decompiler (a known but more specialized tool
  category in the BMW coding community than a general Java decompiler) rather than anything genuinely used so far.

**Effort estimate, revised again:** the hoped-for shortcut (plain Java decompilation) led to the wrong subsystem; the
right target (`nbt.prg`) is now precisely located but back to needing specialized BEST/2 tooling rather than
mainstream Java reverse-engineering. Net: somewhere between the two earlier estimates — concretely scoped (one
specific file, already in hand, no further acquisition needed) but not as easy as hoped.

**BEST/2 tooling check (2026-12-08): harder than hoped, plausibly a dead end.** `nbt.prg` is compiled EDIABAS SGBD
bytecode (BEST/2 source → BEST/1 → compiled binary, per the chain below). Three sources checked:

- **`radelbro/BimmerDis`** (active, 39 stars) XOR-decrypts and disassembles `.prg` files to readable job
  names/comments/result variables with a **raw opcode-level body** (`push`/`pop`/`move`/`xor`/`jpl`-style stack-
  machine instructions, not decompiled pseudocode) — demonstrated on a real engine-ECU `SEED_KEY` job, so this kind
  of job is in principle traceable by hand once disassembled. **But** its one documented failure case is a UDS-
  generation ECU file (DS2 no longer applies) — the tool's confirmed-working set is all **pre-UDS (DS2) ECUs**, and
  `nbt.prg` is UDS-based, so there is a real chance it does not run cleanly against it at all. Untested here.
- **`uholeschak/ediabaslib` maintainer** (a mainstream EDIABAS reimplementation project) is blunt about the ceiling:
  *"Best/2 is always converted to Best/1 and then compiled to the .prg... decompilation is basically not really
  possible. You could only execute the files... You can't 'extract' jobs."* Their only concession: raw data tables
  can be pulled out, but with no documentation of what the values mean.
- **A third-party job listing for exactly this file** (`emdzej/ediabasx-docs-sgbd`, provenance/toolchain
  undocumented) already lists all 112 jobs of `nbt.prg` — and **none is named like a dedicated `SEED_KEY`/
  `SICHERHEIT` job** (unlike the DS2 engine-ECU example). On a UDS-generation ECU, SecurityAccess most likely lives
  wrapped inside generic jobs such as `DIAG_SESSION_LESEN`/`DIAGTUNNELLING_UDS` rather than as its own isolated job —
  harder to locate even if a disassembler works at all.
- **Separately:** BMW AG has already DMCA-takedown'd one GitHub repo of decompiled EDIABAS SGBD files
  (`piersholt/ediabas-sgbd`, cited reason: "unauthorized reproduction of its source code"). Private analysis of
  files from one's own licensed ISTA-P install is a different situation, but **publishing any extracted result**
  (algorithm, disassembly, job tables) from this repo would carry the same takedown risk.

**Conclusion: likely a dead end, not pursued further.** Combining an untested tool with a documented failure mode on
exactly this file's generation, an EDIABAS expert's flat "not really possible," and SecurityAccess apparently not
being its own isolated job on this UDS-era ECU, the realistic effort is open-ended ("weeks, uncertain outcome")
rather than the earlier "days to weeks" estimate — and even success would be risky to document publicly. Method E
(serial console, below) remains the recommended path: no software-trust question, no reverse-engineering dependency,
no legal exposure from publishing results.

### E. Serial console (UART) on the Jacinto board — invasive fallback, but free and key-independent
Open the case and attach a USB-serial adapter (**115200 bps, 8N1, no flow control**) to the debug UART (RX/TX/GND).
From the unit's own `syset` configuration shell you set the debug flag and reboot — no SecurityAccess key, no paid
tool, no HU Tool. The flag on the **original NBT** is `SYS_DEBUG` (community reports: `sysetshell` → `connect` →
`login …` → `setk SYS_DEBUG=0x01` → `store` → `exit`, then reboot; NBT Evo uses `sysetshellevo` and a different
value, out of scope here). The root password is **not** reproduced in this repo (see "Credentials" below); the
`syset` login name, the exact pinout and the full command sequence are now documented upstream in
[docs/SSH-ACCESS-SERIAL.md](SSH-ACCESS-SERIAL.md) (merged from `JayJay3071/nbt-android-auto`, 2026-12-08),
including the ISTA fault this leaves behind and how to clear it.

This is the only genuinely free route that does **not** depend on either the HU Tool or the SecurityAccess key, so it
is the fallback when B, C and D fail (see below) — and, per the research in this document, B and D are now both
confirmed dead ends for this car, so E is the recommended next step. The cost is disassembly (warranty/risk) and
finding the UART pads — **not a blocker here: the unit on this car has already been disassembled before**, so the
pinout step in [SSH-ACCESS-SERIAL.md](SSH-ACCESS-SERIAL.md) can be followed directly. Reports in the same community
threads are mixed: some units came up fine, others boot-looped or showed *"NO SIGNAL"* after the change, and at
least one needed EEMC re-flashing — treat it as the last resort, after the Phase 0 coding backup, and do not run
`shutdown` (reboot only via the ZGW reset or the sleep cycle).

**Important clarification (2026-12-08): `SYS_DEBUG=0x01` does not enable SSH alone.** The source thread for this
method is itself titled "IPL, Serial, Telnet **and** SSH" — multiple sources agree the flag brings up a broader debug
mode that starts **both sshd and telnetd together**, not a dedicated SSH-only switch; no documented way exists to
get one without the other. Telnet is unencrypted, so this is a wider attack surface than "just SSH" while the flag is
set — bounded to the physical ENET/diagnostic network (no over-the-air exposure), but worth knowing before leaving it
enabled long-term. The same source thread also documents a separate, lower-level **"IPL"** (bootloader) serial-debug
entry (grounding the unit's RX line at boot) — a different capability reachable over the same UART, not part of the
SSH/Telnet flag itself and not needed for this project's purpose.

### F. E-Sys / FDL — not applicable for the unlock itself
E-Sys has no SSH-enable job; FDL only changes NCD parameters, not sshd. E-Sys is used here only for the coding
backup/restore and as a recode fallback.

### G. Bimmerfest "Enable SSH" guide — community path, mechanism unconfirmed
Upstream's `README.md` (merged 2026-12-08) now lists a third community route alongside FeatureInstaller and the
serial method: the [Enable SSH guide on Bimmerfest](https://www.bimmerfest.com/threads/enable-ssh.1495527/), reported
by upstream as used successfully by a community member. The underlying mechanism (paid tool, PRG job, or something
else) is not stated in that thread summary, so it cannot yet be mapped onto A–F above — read the thread before relying
on it, and update this section once it is clear which method it actually is.

### Are there other free routes? (research, 2026-12)
A fresh search of the community sources turned up **no fourth mechanism** for the original NBT beyond the ones above
(the Bimmerfest guide in method G is a fourth *reported* route, but its mechanism is still unconfirmed — see there).
What is confirmed maps onto B/C/E:
- **Tool32 `steuern_ssh_aktivieren`** (method B): widely cited, but for the original NBT it needs a **Level-5 /
  SecurityAccess key**; a PRG-only route over OBD is reported as *"not possible … requires handshake with the unit
  using a level 5 key"*. On the 2022 firmware the job is missing anyway (#49).
- **UART `syset` / `SYS_DEBUG`** (method E): the one route that needs **neither** the HU Tool **nor** a paid key —
  only a USB-serial adapter and disassembly. Details folded into method E above.
- **FeatureInstaller / flashxcode / TurboCode** (method A): all **paid** code injectors.
- The **NBT Evo** `OPT_DEBUG`/`starter.cfg` unlockers (e.g. nbt-evo-ssh-unlocker) and the MGU/iDrive7 debug-image
  route are a **different platform** and do not apply to the original HU_NBT.

So the free options remain: B (if the job and key happen to be present — unlikely here), C (HU Tool, verified), and
E (UART, invasive). There is no documented key-free, non-invasive, free method for this firmware.

## Test procedure for this car

The two goals of this test are (1) activating SSH by a documented, device-own mechanism and (2) backing up and
inspecting the old NBT's own data. The phases below cover both. **Close Tool32 / E-Sys / ISTA between phases** — only
one diagnostic client may use the gateway port 6801 at a time (that includes `nbt_ssh_probe.py`).

### Phase 0 — Backup before any change (no SSH needed)
E-Sys: read and save the **SVT**, **FA**, and the HU coding (**CAFD/NCD**) of `HU_NBT`. Confirm the ECU is `HU_NBT`
(not `HU_NBT2` / `HU_MGU`). Note the I-Stufe and HU software version. This is the only backup possible before SSH is
up, and the basis for recovery (see below).

### Phase 1 — Baseline (read-only)
```
python3 scripts/nbt_ssh_probe.py --json --out baseline-before.json
```
HSFZ discovery, a TesterPresent to ECU `0x63`, and a TCP scan of ports 22 / 23 / 31 with an SSH-banner read of any open
port. Expected on a stock unit: diag OK, NBT reachable, 22/31 closed. A result of **`unreachable`** means the network
setup is wrong (cable, IP, one Ethernet adapter, no VPN), **not** that SSH is closed — fix that first. Keep
`baseline-before.json` for the comparison in Phase 3.

### Phase 2 — Method B check (read-only)
Tool32 `status_ssh` and the HU job list — step-by-step in [SSH-TOOL32.md](SSH-TOOL32.md). If a working SSH job exists,
done — free. On the 2022-era firmware this job is likely absent (issue #49).

### Phase 3 — Method C (verified free route)
HU Tool 2.6 → `UPD…bin` on FAT32/MBR → sleep cycle or reboot with the stick inserted. Step-by-step:
[SSH-HU-TOOL.md](SSH-HU-TOOL.md). After each attempt, compare against the baseline and watch for **port 31**:
```
python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json
```
If C fails: **FeatureInstaller / flashxcode** (method A), the UART route (method E), or the Bimmerfest guide
(method G, mechanism unconfirmed).

### Phase 4 — Data backup (first thing after login, before installing anything)
```
python3 scripts/nbt_data_backup.py --list-only --out nbt-survey        # survey first, download nothing
python3 scripts/nbt_data_backup.py --out nbt-backup-YYYYMMDD           # read, verify, SHA-256, manifest
```
Success = exit code 0, every regular file `ok`, `manifest.json` present. See the Data-backup section below for the
pitfalls this helper handles. Copy the folder off the laptop and keep it read-only.

### Phase 5 — Inspect
Read the backup offline (`manifest.json`, the files). Nothing is written back to the car.

Track the upstream discussion in
[JayJay3071/nbt-android-auto#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) — same car and firmware.

### Test log (this car)

**2026-12-08 — Phase 1 (baseline) done, Phase 2 (Tool32) confirmed a dead end.**

- Phase 1: `scripts/nbt_ssh_probe.py --json --out baseline-before.json`. Gateway discovered at `169.254.19.65`;
  diagnostic channel OK (TesterPresent answered `7E`); port 22 **closed**, port 23 **closed**, port 31 **timeout**
  (not an actively refused `closed` like 22/23, but SSH still counts as closed — no banner, nothing listens).
  `ssh_open: false`. Baseline file kept at the repo root (`baseline-before.json`, gitignored — not committed, it
  names the gateway's internal IP) for the Phase 3 comparison.
- Phase 2: Tool32 loaded `NBT.prg` (the HU SGBD) successfully; `IDENT` and `INFO` both returned `JOB_STATUS = OKAY`,
  confirming the ENET/HSFZ diagnostic channel works end to end from Tool32, not just from the probe script. The job
  list has **no** job named `ssh`, `telnet` or `_JOBS`. `_DEV_UDS.prg` — where issue #49's reporter found the same
  absence — is not even present in this laptop's `C:\EDIABAS\ECU\` folder, one step further than #49 (there the file
  loaded but was job-less; here it doesn't exist at all). **Method B is closed for this car/EDIABAS install.**
- Decision: proceed to **Method C** (HU Tool 2.6, USB-BIN) next, per [SSH-HU-TOOL.md](SSH-HU-TOOL.md). Phase 0
  (E-Sys coding backup) has not been confirmed done yet — do that before generating/using the USB stick.

## SSH client shortcut

The NBT runs a legacy OpenSSH (5.2) on a non-standard port after method C, so pin the algorithms once in
`~/.ssh/config`:

```
Host nbt
    HostName 169.254.199.99
    Port 31
    User root
    HostKeyAlgorithms +ssh-rsa
    MACs +hmac-sha1
```

Then just `ssh nbt`. After method B (if it opened port 22) use `ssh -p 22 nbt`.

## Using your own key instead of (or alongside) the root password

**Root's `$HOME` is `/dev/shmem`** (QNX's shared-memory namespace, RAM-backed, wiped on every reboot) — a key dropped
into `~/.ssh/authorized_keys` would not survive a restart. Persistent key-based login needs the file `sshd_config`
actually points at.

**Confirmed on this car (2026-12-20):**

- `AuthorizedKeysFile` in `/etc/ssh/sshd_config` is already set to an **absolute path**, `/etc/ssh/authorized_keys` —
  not the `~/.ssh` default (which would have been useless given the `$HOME` above). OpenSSH 5.2 (the version here)
  only supports a single path in this directive, not a space-separated list, so this one file is the only place a
  key can go.
- `/etc/ssh/authorized_keys` already contains **one key from the factory image**:
  `environment="LD_LIBRARY_PATH=/boot/lib:/lib:/usr/lib" ssh-rsa AAAA… public key for target access via ssh`. The
  comment and the `environment=` prefix match QNX Momentics' own wording when it sets up SSH target access for
  remote deployment/debugging — most likely a build/development key from BMW or the Tier-1 supplier, not something
  an owner holds the private half of. **Leave it in place** (`authorized_keys` takes one key per line; appending a
  second line does not disturb the first) rather than overwriting it.
- `/etc/ssh/sshd_config` and `/etc/ssh/authorized_keys` both resolve (`df`) to **`/dev/sda0t179`**, the same
  persistent QNX6-FS partition already used elsewhere in this repo (`/fs/sda0`) — not a read-only boot image/IFS as
  first suspected. A plain `cp` into that path failed with "Read-only file system", but the partition is simply
  **mounted read-only as policy**, not physically write-protected:
  ```sh
  mount -u -o rw /fs/sda0          # remount read-write
  cp /etc/ssh/authorized_keys /fs/sda0/opt/sys/authorized_keys.orig-backup   # write access confirmed
  mount -u -o ro /fs/sda0          # remount back to read-only afterwards
  ```
  This backup/remount round-trip is verified; appending an own key and testing a key-only login is the next step,
  not yet done. The intended procedure, once done:
  ```sh
  mount -u -o rw /fs/sda0
  echo "<your public key, one line>" >> /etc/ssh/authorized_keys
  mount -u -o ro /fs/sda0
  pidin | grep sshd
  kill -HUP <sshd pid>              # reload config without dropping the current session
  ```
  Test with a **second**, parallel session before relying on it (`ssh -o PreferredAuthentications=publickey …`),
  and do not disable password authentication in `sshd_config` — the password login is the only recovery path if the
  key setup turns out wrong.
- This also answers the open point in "Recovery" below about leaving the unit writable: remount `/fs/sda0` back to
  `ro` after any change there, as shown above.

## Recovery

**Never `/sbin/shutdown`** (boot lock, only a battery disconnect clears it). If a step disturbs the unit:

1. **Hangs / black screen after method C:** remove the USB stick, then reset the NBT through the gateway — Tool32 job
   `STEUERGERAETE_RESET` on the HU SGBD (UDS `11 01`, as in [src/idrive/reboot/README.md](../src/idrive/reboot/README.md)).
   Wait several minutes.
2. **Still not up:** let the car go fully to sleep (lock it, wait for bus sleep), then retry.
3. **Coding lost / functions missing:** recode `HU_NBT` from the Phase 0 CAFD/NCD backup in E-Sys.
4. **Last resort:** battery disconnect (also the only cure for a `shutdown` boot lock), then a dealer/ISTA flash.
5. **Open point:** how to *close* port 31 again after method C is not documented in #58 — clarify before the test if
   leaving SSH open is not acceptable. Method B's `steuern_ssh_deaktivieren` only applies if that job exists.

## Issue #49 summary (upstream, same setup)

- Car: F11 530d xDrive 2014 LCI, original NBT, `NBT_O16255A`, BTLD/SWFL `003.013.001`, I-Step `F010-19-03-509`.
- ENET + Tool32 work; SSH ports 22 and 31 closed; HU Tool 2.6 made `UPD01234.bin`; FAT32/MBR USB recognized; menu
  update says "Operation currently not available"; **no SSH job found in `_DEV_UDS.prg`**.
- Comments: pay ~$21 at flashxcode then use the tool (worked for one user); **reboot with the USB stick inserted to
  open port 31**; an unrelated HiCar request.

## Data backup and inspection (the main point of this test)

Once SSH root is up, the goal here is to **back up and inspect the old NBT's data**, not to change the system. What
worked on the matching F11 (issue #58), and the pitfalls:

- **No tar/bzip2:** an on-device `tar` failed with `libbz2.so.1` missing. **SFTP** also failed
  (`subsystem request failed on channel 0`).
- **What worked:** plain **SSH exec channels + `cat`** for binary-safe file reads, driven by a small script that reads
  each file under `/var/opt/hmi/data/rw/`, checks sizes, re-reads to compare, and records **SHA-256** per file. Result:
  55 files, ~990 KB — a verified **file-level** backup (not a full disk/firmware image).
- **Auth timeout:** use `auth_timeout=60` (paramiko); the project installer already does.
- **Scope:** read-only copy and checksum. No `SYS_DEBUG` / persistent-SSH changes were made.

A dedicated read-only backup/inspection helper is `scripts/nbt_data_backup.py` (SSH exec + `cat` + SHA-256, no
SFTP/tar; defaults to port 31 and `/var/opt/hmi/data/rw/`; `--list-only` surveys first). It is the companion to
`scripts/nbt_ssh_probe.py`. It only runs allowlisted read commands (`ls`, `cat`, `wc`, `test`, `id`, `uname`), streams
each file to disk while hashing it, compares the received size against `wc -c`, reads each file a second time to
compare digests, skips symlinks/devices/FIFOs (recording them), never aborts the whole run on one bad file, writes the
manifest incrementally (`manifest.jsonl`) and supports `--resume`. Exit code 0 means every regular file is `ok`.

```
python3 scripts/nbt_data_backup.py --list-only --out ./nbt-survey  # survey types and sizes, download nothing
python3 scripts/nbt_data_backup.py --out ./nbt-backup              # read, verify (double read), SHA-256, manifest
```

### Credentials
The NBT root login and the `syset` login are **deliberately not stored in this repo**. They come from the community
threads (supramkv and the forum threads behind methods C/E). Supply the root password at the `nbt_data_backup.py`
prompt or via the `NBT_SSH_PASSWORD` environment variable; do not pass it on the command line (shell history / `ps`).

## Issue #58 summary (upstream, verified success, same car)

- Same car as #49 (F11 530d xDrive LCI 2014, original HU_NBT, `NBT_O16255A`), installer 2026.11.28, iPhone, €0 cost.
- SSH obtained via the HU Tool 2.6 USB-BIN method → **port 31 open**, root shell confirmed (`uid=0`).
- Verified file-level HMI backup via SSH `cat` (tar/sftp unavailable). Installer wrote 27 payload files; CarPlay,
  Waze and Spotify work.
- Gotchas: the **FA code 6NR** (plus 6NH) must be coded in E-Sys for the menu entry to appear; cracked HU Tool can
  brick the HU / one mirror had malware; first iPhone connect froze once and recovered on retry.

## Safety

Once root is available: **never run `/sbin/shutdown` on the NBT** — it causes a boot lock that only a battery
disconnect clears (`AGENTS.md`). Reboot via the ZGW reset (`src/idrive/reboot/README.md`).

## Warning: this project's uninstaller can remove the SSH setup (found 2026-12-25)

This car has `/var/opt/sys/srm.cfg` and `/var/opt/sys/libsrm.so` that are not from the CarPlay project: the config's
`ToolSpec` loads `libsrm` (very likely the SSH activation; not proven). valinet's release 150 deletes
`/var/opt/sys/srm.cfg` on **Uninstall**, also after an install without SRM (`aa_svc_do_uninstall` in
`src/srm/aa_service.h`), and **Install with SRM** overwrites it (noted in valinet's `docs/SRM.md`). On this car use
neither. A copy of the file's content is in the diagnostic log ZIPs of 2026-12-25.
