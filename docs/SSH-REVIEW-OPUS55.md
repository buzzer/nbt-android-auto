# Review: SSH activation as a test & data backup (Opus 5.5)

Result of the brief in [SSH-TEST-PLAN-OPUS55.md](SSH-TEST-PLAN-OPUS55.md). Originally a pure review; on 2026-12-05, at
the owner's request, **P1 and P2 were implemented directly** (scripts and docs), with nothing run on the car.

> **Implementation status (2026-12-05):** P1 (#1–#8) and P2 (#9–#17) are **done**. Rewriting the scripts also cleared
> most P3 items: #18 (discovery deadline + broadcast fallback), #19 (exit codes), #20 (JSON `schema`/`timestamp`,
> ports as objects), #22 (streaming + idle timeout), #23 (`--list-only` creates no directory), #24 (single password
> path, warning against `--password`), #25 (full OpenSSH fingerprint in the manifest), #26 (Windows-safe filenames),
> #27 (allowlist in the exec wrapper). **Done since:** #28 (one language per doc set) — the owner decided the repo
> language is English, so the German guides were translated. **Still open:** #21 (non-UTF-8 filenames carried as
> bytes — unlikely for HMI data). Changed files: `scripts/nbt_data_backup.py`, `scripts/nbt_ssh_probe.py`,
> `docs/SSH-ACTIVATION.md`, `docs/SSH-TOOL32.md`, `docs/SSH-HU-TOOL.md`. The findings tables below are the state
> **before** the implementation and remain as the rationale. Research on further free SSH methods: §6.

Reviewed: `docs/SSH-ACTIVATION.md`, `docs/SSH-TOOL32.md`, `docs/SSH-HU-TOOL.md`, `scripts/nbt_ssh_probe.py`,
`scripts/nbt_data_backup.py`, against `src/idrive/reboot/nbt_reset.c`, `src/idrive/reboot/README.md` and
`installer/nbt_aa_installer.py` (`find_gateway`, `Nbt`).

Priority: **P1** = wrong result / abort / misleading instructions, **P2** = gap against the test's goal,
**P3** = robustness/convenience.

---

## 1. Findings — prioritized

### P1

| # | Location | Problem | Proposal |
|---|---|---|---|
| 1 | `nbt_data_backup.py:173,177` | `cat` runs with `check=True`. **One** unreadable file (permissions, symlink to a directory, a file deleted mid-run) ends the whole backup via `SystemExit`. Because `manifest.json` is written only at the end (`:204`), there is then **no manifest**, even though files are already on disk. | `check=False`, record the per-file error as `"error": "<stderr>"` in the manifest, carry on. Write the manifest incrementally (see interface, §3). |
| 2 | `nbt_data_backup.py:127-138` | `ls -1ap` only distinguishes "directory / everything else". **Symlinks to directories** get no `/` → `cat` fails → abort (#1). **FIFOs/devices/sockets** count as files: `wc -c <` and `cat` on a FIFO **block** until the 120 s timeout → `SystemExit("Timeout")` → abort. | One type check per entry instead of `ls -p` (see §3, `list_entries`): `[ -L ]`, `[ -d ]`, `[ -f ]`, else "other". Read only regular files; record symlinks with their target (`ls -l`), **do not follow** them. |
| 3 | `nbt_data_backup.py:162,173-192` | The docs promise "checks sizes" (SSH-ACTIVATION.md:103, brief task 3), but the code **does not compare `wc -c`** with `len(data)`. A truncated read is caught only if both reads truncate identically — i.e. not at all. | `size_remote` and `size_local` into the manifest; on mismatch `"status": "size_mismatch"`. |
| 4 | `nbt_data_backup.py:178-192,254` | On `DIFF` (re-read differs) the file is still counted `ok`; the end always prints **`BACKUP OK`** with exit code 0, even on DIFF/skip/error. | Per-file status (`ok`, `diff`, `size_mismatch`, `skipped`, `error`, `not_regular`); a summary per status; exit code `0` only if all regular files are `ok`, else `1`. On DIFF re-read up to N times (the HMI may be writing). |
| 5 | `SSH-TOOL32.md:28-33` | `RemoteHost = 169.254.199.99 ; NBT IP` — diagnostics run per SSH-ACTIVATION.md:22 **through the gateway (ZGW) on TCP 6801**, not to the NBT IP. With the NBT IP Tool32 gets no connection (the NBT does not listen on 6801). The section/key names (`[ENET]`, `DiagnosticPort`, `ControlPort`) are also not verified against the installed EDIABAS version. | `RemoteHost = Auto` as default, alternatively **the gateway IP** from `nbt_ssh_probe.py` (the "gateway: …" line). Note: "check key names against your own `EDIABAS.INI` (version dependent)". The `ping` in step 1 should ping the gateway. |
| 6 | `SSH-TOOL32.md:99`, `nbt_ssh_probe.py:231` | SSH call **without `-p`**. After method C, SSH is on **port 31** (SSH-ACTIVATION.md:30-32, 54); the probe hint `try: ssh root@…` therefore targets the closed port 22 and omits the legacy options. | Probe: print a concrete command with the actually-open port and the legacy options. Tool32 doc: `ssh -p <open port> …` plus a reference to the probe's result port. One shared `~/.ssh/config` block (§2.4). |
| 7 | `SSH-TOOL32.md:102`, `SSH-HU-TOOL.md:63` | "Root password: see SSH-ACTIVATION.md / supramkv thread" — SSH-ACTIVATION.md contains **neither** a password nor a supramkv reference. Dead link. | Drop the SSH-ACTIVATION.md reference; phrase it neutrally: "the root password is deliberately not in this repo; source: community thread (supramkv)". Do not add a password to the repo. |
| 8 | `SSH-HU-TOOL.md:16-17` | "**Back up** coding + **data** first (… backup section there)" — the HMI data backup needs **SSH already running**, so it is impossible before method C. The backup-before-intervention order is not feasible as written. | Split it: **before** the intervention = E-Sys coding backup (FA, SVT, CAFD/NCD) + probe baseline; **right after** the SSH login and **before** any installation = HMI data backup with `nbt_data_backup.py`. |

### P2

| # | Location | Problem | Proposal |
|---|---|---|---|
| 9 | `SSH-ACTIVATION.md:73-82` | "Recommended order" ends at opening SSH. The **second goal (back up & inspect data)** is missing from the order; the backup section sits detached between the issue summaries (`:95`). | Rebuild the order into phases 0–5 (text in §2.1). Move the issue summaries to the end ("sources"). |
| 10 | all three docs | **No before/after baseline.** The probe is mentioned but not saved and not compared; the JSON output has no timestamp. | Probe: `timestamp`, `--out FILE`, `--compare FILE`. Docs: `baseline-before.json` in Phase 1, `after-…json` after each attempt (§2.1, §4). |
| 11 | all three docs | **No recovery procedure** (SSH-HU-TOOL.md:17 even says so itself). | A "Recovery" section in SSH-ACTIVATION.md (text in §2.2). |
| 12 | `SSH-HU-TOOL.md:33-40` | "restart with the stick inserted" with no **how**. A user with a root shell might reach for `shutdown`/`reboot`. | State explicitly: restart **only** via the ZGW reset (Tool32 `STEUERGERAETE_RESET` on the HU SGBD) or the sleep cycle; never `shutdown`. |
| 13 | `SSH-HU-TOOL.md` | Missing: how to **undo** method C (close port 31). For a "test" that belongs in the plan. | Record it as an **open point** ("not documented in #58; clarify before the test"), do not guess. |
| 14 | `nbt_ssh_probe.py:131-146` | Every `OSError` except `ECONNREFUSED` becomes "filtered". `EHOSTUNREACH`/`ENETUNREACH` (NBT unreachable / wrong network) then looks identical to "port filtered" — the "22/31 closed" baseline is worthless. | States `open`, `closed`, `timeout`, `unreachable` (+ `errno`). Overall verdict `nbt_reachable` = at least one port `closed` or `open`. |
| 15 | `nbt_ssh_probe.py` | No non-destructive **SSH banner check**. It would prove, on an open port, that it really is sshd (`SSH-2.0-OpenSSH_5.2 QNX_Secure_Shell`, #58) without logging in. | `--banner` (on by default for open ports): TCP connect, read up to 255 bytes / 2 s, close. Send nothing. Derive `ssh_open` from the banner instead of the hard-coded list `(22, 31)` (`:189`). |
| 16 | `SSH-ACTIVATION.md` / probe | Missing note that only **one diagnostic client** should use gateway port 6801 at a time (SSH-TOOL32.md:18 says it for Tool32/E-Sys). The probe opens 6801 too. | In the probe docstring and Phase 1: "close Tool32/E-Sys/ISTA first". |
| 17 | `SSH-TOOL32.md:19`, `SSH-HU-TOOL.md:16` | Reference to "**step 0**" in SSH-ACTIVATION.md — which does not exist (the section is "Verify the unit first (E-Sys)"). | After the rebuild (§2.1) refer to "Phase 0" / anchor `#phase-0`. |

### P3

| # | Location | Problem | Proposal |
|---|---|---|---|
| 18 | `nbt_ssh_probe.py:57-75` | Discovery without an overall deadline (each stray packet restarts the 4 s timeout) and without the `255.255.255.255` fallback that `nbt_reset.c:68` has. | A deadline like `find_gateway` in the installer; a second attempt on `255.255.255.255`. |
| 19 | `nbt_ssh_probe.py:235` | Exit code always 0 → not scriptable. | `0` = SSH open, `1` = closed, `2` = NBT unreachable, `3` = diagnostic channel broken. |
| 20 | `nbt_ssh_probe.py:204` | The scans' JSON keys become strings (`"22"`), no tool version/time. | `"schema": 1`, `timestamp`, `ports` as a list of objects `{port, state, errno, banner}`. |
| 21 | `nbt_data_backup.py:131` | Filenames are decoded with `errors="replace"`. A non-UTF-8 name becomes `�`, `cat` cannot find the file → abort (#1). | Treat names as bytes (`surrogateescape`), quote the original bytes for the remote command. |
| 22 | `nbt_data_backup.py:78-101,246` | Whole files in RAM; fixed 120 s timeout. With a 128 MB limit and OpenSSH 5.2 on QNX (realistically a few MB/s), a large file runs into the timeout → abort. Harmless for the expected ~1 MB (#58). | Streaming: write chunks straight into `*.part`, SHA-256 incrementally; the timeout as an **idle** timeout (no data for 30 s), not total duration. The second read only hashes, no buffering. |
| 23 | `nbt_data_backup.py:194` | `--list-only` still creates the (empty) output directory. | `makedirs` only without `--list-only`. |
| 24 | `nbt_data_backup.py:227-232` | Both branches prompt for the password identically (dead special case). `--password` ends up in shell history / `ps`. | Reduce to one prompt; recommend `NBT_SSH_PASSWORD` or the prompt in the help. |
| 25 | `nbt_data_backup.py:56,71-72` | `AutoAddPolicy`, fingerprint truncated to 32 hex chars and not in the manifest. | Full fingerprint in OpenSSH format (`SHA256:base64`) into the manifest; optional `--expect-hostkey`. |
| 26 | `nbt_data_backup.py:182` | Remote names with `:`/`?`/`*`/`\` are invalid on Windows (the project tooling is partly Windows). | Replace them when writing, keep the original name in the manifest. |
| 27 | `nbt_data_backup.py` | No defense in depth: `run()` accepts any command. | Allowlist in the wrapper: only `ls`, `cat`, `wc`, `id`, `uname`, `test` plus the fixed listing one-liner; anything else → exception. This also rules out `shutdown` structurally. |
| 28 | language | SSH-ACTIVATION.md is English, SSH-TOOL32/HU-TOOL German. Mixed links. | Pick one language per doc set (owner's decision). **Resolved:** English. |

### Checked and fine

- **HSFZ frame in the probe** (`nbt_ssh_probe.py:98-100`) = `nbt_reset.c:86` except for the UDS part: `00 00 00 04 00 01 F4 63 3E 00`.
  The ack handling (`ctrl 0x0002`), body offset `[2:]` and `7F xx 78` pending match `nbt_reset.c:123-126`.
  A positive `7E` response to `3E 00` is correct (no suppressPosRsp bit).
- **Discovery payload** `00 00 00 00 00 11` = `nbt_reset.c:44` = `find_gateway` in the installer.
- **The probe is non-destructive**: no 0x27/0x2E/0x31/0x11, only TesterPresent and TCP connects.
- **The backup script changes nothing**: only `ls`, `wc`, `cat`, `id`, `uname`; quoting via `shquote` is correct;
  `auth_timeout=60`, port 31 and the legacy note (paramiko 3.x) are consistent with the installer.
- **Port 31 vs. 22**: SSH-ACTIVATION.md and SSH-HU-TOOL.md are consistent (31 after method C). Only SSH-TOOL32.md and
  the probe hint diverged (#6).
- **The `shutdown` ban** is in SSH-ACTIVATION.md:128, SSH-TOOL32.md:85, SSH-HU-TOOL.md:18. It was missing only from
  the restart tip in method C (#12) and as a note in the backup script's docstring.

---

## 2. Text/structure proposals for the docs

### 2.1 New order in `SSH-ACTIVATION.md` (replaces "Recommended order")

```markdown
## Test procedure for this car

### Phase 0 — Backup before any change (no SSH needed)
- E-Sys: read and save SVT, FA, and HU_NBT coding (CAFD/NCD). Confirm the ECU is HU_NBT.
- Note the I-Stufe and HU software version.

### Phase 1 — Baseline (read-only)
Close Tool32/E-Sys/ISTA (one diagnostic client on the gateway at a time), then:
    python3 scripts/nbt_ssh_probe.py --json --out baseline-before.json
Expected: diag ok, NBT reachable, 22/31 closed. "unreachable" means network setup, not SSH state.

### Phase 2 — Method B check (read-only): Tool32 `status_ssh` / job list → SSH-TOOL32.md
### Phase 3 — Method C: HU Tool 2.6 USB-BIN → SSH-HU-TOOL.md
After each attempt:
    python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json

### Phase 4 — Data backup (first thing after login, before installing anything)
    python3 scripts/nbt_data_backup.py --list-only --out nbt-survey.json
    python3 scripts/nbt_data_backup.py --out nbt-backup-YYYYMMDD
Success = exit code 0, all files "ok", manifest.json present. Keep the folder read-only and copy it off the laptop.

### Phase 5 — Inspect
Read the backup offline (manifest.json, files). Nothing is written back to the car.

Fallbacks: method A (FeatureInstaller/flashxcode), method E (UART). See "Recovery" if the unit misbehaves.
```

### 2.2 New "Recovery" section in `SSH-ACTIVATION.md`

```markdown
## Recovery

Never `/sbin/shutdown` (boot lock, battery disconnect only).

1. Unit hangs / black screen after method C: remove the USB stick, then reset the NBT through the gateway
   (Tool32 `STEUERGERAETE_RESET` on the HU SGBD = UDS 11 01, as in src/idrive/reboot/README.md). Wait several minutes.
2. Still not up: let the car go fully to sleep (lock, wait for bus sleep), then retry.
3. Coding lost or functions missing: recode HU_NBT from the Phase 0 CAFD/NCD backup in E-Sys.
4. Last resort: battery disconnect (also the only cure for a shutdown boot lock); then dealer/ISTA flash.
5. Open point: how to close port 31 again after method C is not documented in #58 — clarify before the test.
```

### 2.3 Corrections in `SSH-TOOL32.md`

- Step 1: `RemoteHost = Auto ; or the gateway IP from nbt_ssh_probe.py (not the NBT IP)`,
  note "check key names against your own EDIABAS.INI", `ping <gateway IP>`.
- Step 7: `python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json` (instead of `--scan-gateway`) and
  `ssh -p <port from the probe> …`.
- Password note as in #7.

### 2.4 One shared SSH call (in SSH-ACTIVATION.md, referenced by the other docs)

```
Host nbt
    HostName 169.254.199.99
    Port 31
    User root
    HostKeyAlgorithms +ssh-rsa
    MACs +hmac-sha1
```

Then just `ssh nbt` everywhere. Divergent ports (e.g. 22 after method B) with `ssh -p 22 nbt`.

---

## 3. Draft: the backup helper's interface

```
nbt_data_backup.py [--host H] [--port 31] [--user root]
                   [--remote-dir /var/opt/hmi/data/rw/] [--out DIR]
                   [--list-only]                 # survey; writes DIR/listing.json only if --out given
                   [--verify N]                  # reads per file, default 2; 1 = no re-read
                   [--retries N]                 # extra reads on DIFF, default 2
                   [--max-file-mb 128]
                   [--idle-timeout 30]           # seconds without data, not total duration
                   [--resume]                    # skip files already "ok" in DIR/manifest.jsonl
                   [--expect-hostkey SHA256:...]
                   [--no-inspect]
Exit: 0 all regular files ok | 1 some not ok | 2 connection/auth failure
```

Building blocks:

```python
def list_entries(nbt, directory) -> list[Entry]:
    """One exec per directory; type from test, not ls -p. Entry(name_bytes, kind in {f,d,l,o}, link_target)."""
    # remote: cd DIR && for f in .* *; do
    #   case "$f" in .|..) continue;; esac; [ -e "$f" ] || [ -L "$f" ] || continue
    #   if [ -L "$f" ]; then t=l; elif [ -d "$f" ]; then t=d; elif [ -f "$f" ]; then t=f; else t=o; fi
    #   echo "$t $f"; done
    # (Newline-free names assumed; verify on the unit with --list-only first. If the shell lacks [ -L ],
    #  fall back to parsing the mode column of `ls -la`.)

def fetch(nbt, path, dest_part, idle_timeout) -> (size, sha256):
    """Stream `cat -- path` into dest_part chunk by chunk, hashing on the way. No full-file buffer."""

def backup_file(nbt, entry, ...) -> dict:
    """wc -c, then fetch, then (verify-1)x hash-only re-read; retry on DIFF; rename .part -> final on ok.
    Returns {path, kind, size_remote, size_local, sha256, reads, status, error?, link_target?}."""
```

Manifest: `manifest.jsonl` (one line per file, written immediately → abort-safe, the basis for `--resume`) plus a
final `manifest.json` with a header (`created`, `host`, `port`, `hostkey_sha256`, `remote_dir`, `id`, `uname`, counts
per status, `tool_version`).

Allowlist in `run()`: allowed first tokens `ls cat wc id uname test cd` plus the fixed listing one-liner.

---

## 4. Draft: probe extensions

```
nbt_ssh_probe.py ... [--banner/--no-banner] [--out FILE] [--compare FILE]
JSON:
{ "schema": 1, "timestamp": "...", "nbt": "...", "gateway": "...", "gateway_source": "...",
  "diag": {"result": "ok", "message": "..."},
  "nbt_reachable": true,
  "nbt_ports": [{"port": 31, "state": "open", "errno": null, "banner": "SSH-2.0-OpenSSH_5.2 QNX_Secure_Shell"}],
  "ssh_ports": [31] }
--compare: prints only changed fields, e.g. "port 31: closed -> open (SSH-2.0-OpenSSH_5.2 ...)".
Exit: 0 SSH open | 1 closed | 2 NBT unreachable | 3 diag channel failed
```

---

## 5. Recommended implementation order

1. Backup script: #1–#4 (robustness, status, exit code, size comparison) and #2 (file types). Before that,
   `--list-only` on the car should show whether `[ -L ]` works in the QNX shell.
2. Docs: #5–#8 (wrong instruction parts), then the phase structure + Recovery (§2.1/2.2).
3. Probe: #14, #15, #10 (baseline/compare), #6 (hint text), then P3.
4. Backup streaming/resume (#22) only if `--list-only` shows large files.

---

## 6. Research: further free SSH methods without HU Tool / paid tools

The owner's question: beyond the HU Tool and external (paid) tools, are there other ways to enable SSH on the
**original** HU_NBT (QNX, F-series, not NBT Evo/MGU)? Researched 2026-12-05 across the relevant community sources
(GitHub issues #49/#58, the car1337 thread, assorted tuning blogs). Result: **no fourth mechanism** — everything maps
onto the known methods B/C/E.

| Route | Cost | HU Tool needed? | Key needed? | For original NBT? | Assessment |
|---|---|---|---|---|---|
| **B — Tool32 `steuern_ssh_aktivieren`** | free (BMW tools) | no | **yes, Level-5/SecurityAccess** | job usually absent on 2022 firmware (#49) | PRG-only over OBD per the source "not possible … requires handshake with the unit using a level 5 key" |
| **C — HU Tool 2.6 USB-BIN** | free | **yes** | no | yes, verified (#58) | the verified free route; vet the tool's origin (malware/brick reports) |
| **E — UART `syset`/`SYS_DEBUG`** | free (only a USB-serial adapter) | **no** | **no** | yes (community) | `sysetshell` → `setk SYS_DEBUG=0x01` → `store` → reboot, 115200 8N1; invasive (open the case), mixed success reports (boot loops, "NO SIGNAL", one EEMC refill) |
| A — FeatureInstaller / flashxcode / TurboCode | **paid** | no | ships the key | yes | code injectors; outside the "no paid tool" scope |
| NBT-Evo `OPT_DEBUG`/`starter.cfg` unlockers, MGU/iDrive7 debug image | partly free | — | partly an L5 key | **no (different platform)** | does not transfer to the original HU_NBT |

**Conclusion:** the only free method without the HU Tool **and** without a key is the **UART console (E)** — invasive,
but key- and tool-independent. Without opening the case, C (HU Tool) remains the only verified free route for this
firmware; B fails on the missing job or the L5 key. There is no documented key-free, non-invasive, free method for this
software level. The details are folded into `docs/SSH-ACTIVATION.md` (method E, section "Are there other free
routes?"). Default passwords/logins were deliberately **not** carried over.

Sources: GitHub issues [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) and
[#58](https://github.com/JayJay3071/nbt-android-auto/issues/58); the car1337 thread "Open SSH for BMW NBT, NBT EVO
unit"; tuning blogs on SSH activation (CIC/NBT/NBT-Evo/MGU). All user reports, not manufacturer-verified.
