# Review brief for Opus 5.5 — SSH activation as a test & data backup (review)

This document is the **brief to the Opus 5.5 model**: review the current plan around SSH activation of the NBT for
**consistency** and **improvement opportunities**, and make **concrete improvement proposals**. It is a pure review
brief at the docs/plan level.

## Context and scope (please read first)

- **Own car, own data.** This is about a **BMW F11 (2014), original HU_NBT** belonging to the requester. The purpose
  is **interoperability and data backup on one's own device** — none of it concerns third-party systems.
- **Narrow test purpose:** (1) reproduce the **SSH activation as a test** and (2) **back up and inspect the old NBT's
  data** (a read-only file backup of one's own HMI data plus checksums).
- **Explicitly not part of the task:** no hacking, no reverse engineering, no exploit development, no bypassing of
  protection mechanisms on third-party devices, no sharing of keys/passwords. The activation uses the **documented,
  device-own mechanisms** (manufacturer diagnostics or the official USB update), as described in the sources.
- **Safety guardrails that must be preserved in the review:** non-destructive steps first; **never `/sbin/shutdown`**
  on the NBT (boot lock, only a ZGW reset restarts it); back up coding and data before every intervention.

The review is thus an ordinary technical documentation and plausibility check within a legitimate, authorized
self-test.

## Artifacts to review (current state in the repo)

- `docs/SSH-ACTIVATION.md` — the overall plan: methods A–F, recommended order, transport facts (HSFZ), backup
  section, summaries of issues #49 and #58.
- `docs/SSH-TOOL32.md` — step by step for Tool32 (method B).
- `docs/SSH-HU-TOOL.md` — step by step for HU Tool 2.6 USB-BIN (method C, verified on an identical car).
- `scripts/nbt_ssh_probe.py` — non-destructive recon script (HSFZ discovery, TesterPresent, port scan 22/23/31,
  `--json`, `--scan-gateway`).
- `scripts/nbt_data_backup.py` — non-destructive backup/inspection helper (SSH exec + `cat`, SHA-256 manifest,
  port 31, `--list-only`); mirrors the installer's connection/exec code.
- HSFZ reference implementation: `src/idrive/reboot/nbt_reset.c`, `installer/nbt_aa_installer.py`.
- Upstream evidence: issues [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) (same car, the SSH job is
  missing from `_DEV_UDS.prg`) and [#58](https://github.com/JayJay3071/nbt-android-auto/issues/58) (same car, verified
  success: port 31 via HU Tool, file backup over SSH `cat`).

## Tasks for Opus 5.5

1. **Check consistency** across all documents: contradictions, stale statements, inconsistent details (e.g. port 22
   vs. 31, legacy SSH options, order of methods, cross-references between the files).
2. **Completeness/gaps** against the narrow test purpose: does the plan cover both goals cleanly (test the activation +
   back up & inspect data)? Is a **recovery procedure** missing? Is a clear **before/after baseline** missing (port
   scan, `--json` comparison)?
3. **Review the data backup:** `scripts/nbt_data_backup.py` already exists (SSH exec + `cat`, recursive over
   `/var/opt/hmi/data/rw/`, size / double-read comparison, SHA-256, `manifest.json`, `auth_timeout=60`, port 31,
   `--list-only`). Opus 5.5 should assess it against the #58 approach and check edge cases:
   - file listing only via `ls` (the NBT build may lack `find`) — is the recursion robust? Names with special
     characters/newlines? Symlinks/device files under `rw/`?
   - memory: `run()` buffers whole files in RAM — is the size limit enough? Is streaming needed?
   - error paths (timeout vs. permissions vs. not readable), resume, completeness check against `wc -c`.
4. **Script review** `nbt_ssh_probe.py`: correctness of the HSFZ frames against `nbt_reset.c`, timeout/error paths,
   sensible additional non-destructive checks (e.g. reading the SSH banner without logging in), the port list.
5. **Risks/guardrails**: verify that each method is non-destructive first, that the `shutdown` ban is clear
   everywhere, and that the backup-before-intervention order holds.
6. **Prioritized improvement proposals** with concrete, actionable steps.

## Desired result

- A **prioritized findings list** (each: file/line location, problem, proposal).
- Concrete **text/structure proposals** for the docs and a **draft of the backup helper's interface**.
- **No execution** of interventions on the car; no destructive steps. Proposals, not faits accomplis, unless the
  requester explicitly asks for them.

## Non-goals

No obtaining/sharing of passwords or keys, no instructions for attacking third-party devices, no reverse engineering
of protected binaries. The SecurityAccess key of the original NBT is **not** a subject of this review; if a method
needs it (method A/D), that is noted only as a precondition, not solved.
