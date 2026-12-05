# Checking / enabling SSH on the NBT with Tool32 (step by step)

This guide is the **low-risk Phase 2** from [SSH-ACTIVATION.md](SSH-ACTIVATION.md): using **Tool32** (EDIABAS) over the
ENET cable to read the SSH status of the **original HU_NBT** and, if the matching job exists, to enable it.

> **Important expectation:** on the late software level (I-Stufe from ~2019, HU software from 2022) the SSH job may
> **not exist at all**. That is exactly what issue #49 reports for an identical F11 (`NBT_O16255A`): no SSH job was
> found in `_DEV_UDS.prg`. If so, Tool32 is not the way — use method C (HU Tool 2.6 USB-BIN) or A (FeatureInstaller).
> Reading the status in this guide is still **non-destructive**, so it is worth doing first.

## 0. Prerequisites

- Windows laptop with **EDIABAS + Tool32** (part of "BMW Standard Tools" / the ISTA-P environment; Tool32 lives e.g.
  at `C:\EDIABAS\BIN\TOOL32.EXE`).
- **ENET cable** (OBD → Ethernet), ignition on (terminal 15 / engine off is enough).
- E-Sys / ISTA **closed** — only one diagnostic program on the ENET bus at a time.
- Back up the **coding (FA + CAFD/NCD)** with E-Sys first (see SSH-ACTIVATION.md, Phase 0).

## 1. Point EDIABAS at ENET

EDIABAS talks over OBD by default. For ENET, edit `C:\EDIABAS\BIN\EDIABAS.INI` (back it up first):

```ini
[Configuration]
Interface = ENET

[ENET]
RemoteHost       = Auto             ; recommended; alternatively the GATEWAY IP, NOT the NBT IP
DiagnosticPort   = 6801
ControlPort      = 6811
```

- Diagnostics run through the **gateway (ZGW) on TCP 6801**, not directly to the NBT IP (the NBT does not listen
  there). `RemoteHost = Auto` lets EDIABAS find the gateway itself via the HSFZ broadcast. If you want a fixed IP,
  enter the **gateway address** — it is shown in the output of `nbt_ssh_probe.py` (the "gateway: …" line).
- The key and section names (`[ENET]`, `DiagnosticPort`, `ControlPort`) depend on the EDIABAS version — compare
  against your existing `EDIABAS.INI` and back it up first.
- Check that the laptop is on the right network: the gateway must answer `ping <gateway IP>` (only one active
  Ethernet adapter, Wi-Fi off, no VPN, firewall open for the 169.254.x.x network).

## 2. Start Tool32 and load the NBT SGBD

1. Start `TOOL32.EXE`.
2. **File → Load SGBD/group file** (or the folder icon). The SGBD files (`*.prg`) live in `C:\EDIABAS\ECU\`.
3. Load the head-unit SGBD. Candidates, try in this order:
   - **`HU_NBT`** (the regular HU SGBD),
   - **`_DEV_UDS`** (the generic UDS SGBD — where the #49 author looked),
   - possibly a group file like **`d_mostgw`** / `HU_NBT.grp` if none of the individual ones fit.
4. After loading, Tool32 shows the SGBD's **job list** on the left.

## 3. Test communication (non-destructive)

Before anything SSH-related runs, confirm contact:

1. In the job list pick a pure read job, e.g. **`IDENT`**, **`INFO`** or **`FS_LESEN`** (read the fault memory).
2. Run the job by double-click (leave parameters empty).
3. The result window must show **`JOB_STATUS = OKAY`** with sensible data. Errors like `IFH-0018` or `IFH-0003` mean
   the interface/connection is wrong → back to step 1.

## 4. Read the SSH status

1. In the job list look for a job with **`SSH`** or **`TELNET`** in its name. Common names:
   - **`status_ssh`** (read status — read-only),
   - `steuern_ssh_aktivieren` / `steuern_ssh_deaktivieren` (toggle),
   - alternatively `steuern_routine` (with arguments).
2. Run **`status_ssh`** by double-click (parameters empty).
3. Read the result: a status variable shows `aktiv`/`inaktiv` or `1`/`0`.

**No SSH job in the list?** Then this route is closed on your level (as in issue #49). Do not keep searching/guessing
— continue with method C/A in SSH-ACTIVATION.md. To document it, export the whole job list: **File → print / as text**,
or run the job **`_JOBS`** (lists all jobs of the SGBD).

## 5. Enable SSH (only if `status_ssh` exists and reports "inaktiv")

1. Select the job **`steuern_ssh_aktivieren`**.
2. Parameter: usually leave it **empty**; if the SGBD wants a value, use **`1`** (enable) or `0` depending on the PRG.
   If unsure, check the job description (Tool32 shows arguments/results per job).
3. Run it. Watch for **`JOB_STATUS = OKAY`**. A negative UDS response (`7F …`) means rejected — often because
   **SecurityAccess (UDS 27)** is missing; then this route does not work and you need the key
   (FeatureInstaller/flashxcode).
4. Run **`status_ssh`** again → it must now show "aktiv".

## 6. Restart the NBT (required so the service comes up)

- **Not** `shutdown`. Restart via the ZGW reset: the Tool32 job **`STEUERGERAETE_RESET`** on the NBT SGBD, or after
  installation the **"Restart NBT"** button (see [src/idrive/reboot/README.md](../src/idrive/reboot/README.md)).

## 7. Check whether SSH is open

On the laptop in the ENET network:

```
python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-tool32.json
```

(The baseline `baseline-before.json` comes from Phase 1 in [SSH-ACTIVATION.md](SSH-ACTIVATION.md).) If the scan shows
**port 22 or 31 = open**, log in on exactly that port — the probe already prints the matching `ssh` command, e.g. for
port 22:

```
ssh -p 22 -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@169.254.199.99
```

Easier is the `~/.ssh/config` block from [SSH-ACTIVATION.md](SSH-ACTIVATION.md) (then just `ssh nbt`). If the password
prompt appears, SSH is enabled. The root password is deliberately not stored in this repo (see "Credentials" in
[SSH-ACTIVATION.md](SSH-ACTIVATION.md)).

## Closing SSH again later

- The job **`steuern_ssh_deaktivieren`**, or **`steuern_routine`** with the argument **`TELNET_ZUGANG_AUS`**, then an
  NBT reset via the ZGW.

## Error patterns in brief

| Symptom | Cause / remedy |
|---|---|
| `IFH-0018`, `IFH-0003`, `IFH-0010` | interface/connection: `EDIABAS.INI` on ENET, IP, one adapter only, no VPN |
| job runs but `JOB_STATUS ≠ OKAY` | wrong SGBD loaded — try another PRG (step 2) |
| response `7F 27` / `7F 31` / `7F 2E` | SecurityAccess needed — no Tool32 route without the key → method A |
| no `*ssh*` job present | not supported on this level → method C (HU Tool 2.6) / A |

---

Next step if Tool32 does not work: the **USB-BIN method** (HU Tool 2.6, leave the stick inserted and restart → port
31) from [SSH-ACTIVATION.md](SSH-ACTIVATION.md).
