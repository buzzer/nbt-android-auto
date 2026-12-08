# Enabling SSH on the NBT with HU Tool 2.6 (USB-BIN) — method C

The **free route** from [SSH-ACTIVATION.md](SSH-ACTIVATION.md), **verified on an identical car**: issue
[#58](https://github.com/JayJay3071/nbt-android-auto/issues/58) documents exactly this success on an
**F11 530d xDrive LCI 2014, original HU_NBT, `NBT_O16255A`** — the same setup as yours. The steps below are that
author's documented procedure.

> **Their result:** after the USB-BIN procedure, **TCP port 31 was open** (port 22 stayed closed), root login over
> SSH worked (`uid=0(root)`). This project's installer can choose the SSH port freely — important for port 31.

## Important warnings first

- **HU Tool is community software, not a BMW tool.** Issue #58 reports that **cracked/dubious versions have bricked
  head units** and that one mirror contained **malware**. Download the tool only from a source you trust, scan it
  first (VirusTotal), and work at your own risk.
- **No verified-safe download source is known as of 2026-12-08.** In issue #58, the author who generated the working
  `UPD01234.bin` was asked three times for a download link (by `karolp1993`, `ebuchiycryptan`, `andriyyavor-dot`,
  `sayskill-dot`) and once promised to send it — **the link was never posted in the thread**. Another commenter
  suggested `binunlock.com` instead; that site has only a handful of Trustpilot reviews and no independent
  confirmation it serves an unmodified HU Tool 2.6, and the very next reply in the same thread (`OrpheeGT`) repeated
  the brick warning above. Treat any copy you do find as unverified: check its hash against VirusTotal yourself
  before running it, ideally in an isolated VM, never on a machine you can't afford to lose.
- **A trusted Bimmerfest member directly disputes that this `.bin` enables SSH at all.** The Bimmerfest thread
  ["Enable SSH"](https://www.bimmerfest.com/threads/enable-ssh.1495527/) (read via a PDF export, since the thread
  itself sits behind that forum's bot/AI paywall for automated fetches) has the same original poster describing this
  exact procedure — `HU TOOLS → Patching → NBT-SSH → Generate` — and linking a Mega.nz folder with the tool; a
  decompile of the generated `.bin`'s `plugin_cb_main` posted there is the one quoted above (`pfctl -d`; `sshd -p
  31`; loop). But `shawnsheridan` (69,000+ posts, member since 2009) states flatly in the same thread: **"HUTool does
  NOT make a .bin file to enable SSH. ... The .bin file you created is to patch FSC Certificates, not Enable SSH."**
  and that Feature Installer is "the only option I am aware of" to simply enable SSH. A third poster (`galileochina`)
  tried the same generate-and-rename steps and got a suspiciously small ~10 KB `.bin`, doubted it would work, and
  never risked using it. This project's own issue #58 (same car model) reports success with this exact method, so
  the decompiled `sshd -p 31` loop is plausibly real for at least some HU Tool version/menu option — but the
  community itself has not resolved whether "NBT-SSH" in the Patching menu reliably produces that, or produces an
  FSC-certificate patch instead depending on version/selection.
  **Likely resolved (2026-12-08):** inspecting this car's own ISTA-P/PSdZData install (see "Research" under method D
  in [SSH-ACTIVATION.md](SSH-ACTIVATION.md)) found that BMW's **Secure Feature Activation (SFA)** — the certificate
  system behind FSC/NCD codes — is a completely separate mechanism from the UDS SecurityAccess that would gate an
  SSH-enabling diagnostic routine. `shawnsheridan` and the issue #58/this-thread's original poster were plausibly
  both right, just about two different BMW security subsystems: HU Tool's "NBT-SSH" patch most likely touches SFA
  (hence "patches FSC Certificates"), while the decompiled `sshd -p 31` loop gets onto the device through the USB
  software-update loader accepting unsigned/malformed content (the same class of weakness KeenLab's BMW research
  used for code execution) — a different bypass again, needing no SecurityAccess key at all. Still not independently
  confirmed end-to-end; noted here as the most consistent explanation found so far, not a proven one.
  Distribution in that thread is almost entirely by
  private message (dozens of "PM sent." replies since October 2026), not public, hash-checkable links, so none of
  the copies in circulation there are independently cross-verified either. (Also noted there: a separate free tool,
  "Bavarian SSH Client", is reported working — but only for **NBT Evo**, not the original HU_NBT this project and
  your car use.)
- **Order of the backups** (the data backup needs SSH already running, so it only happens **after** this method):
  - **Beforehand (Phase 0, no SSH):** back up the SVT, FA and HU coding (CAFD/NCD) with E-Sys — the only backup
    possible now, and the basis for recovery.
  - **Right after login, before any installation (Phase 4):** back up the HMI's own data with
    `scripts/nbt_data_backup.py`.
  - The **recovery procedure** is now in [SSH-ACTIVATION.md](SSH-ACTIVATION.md) (the "Recovery" section).
- **Never `shutdown`** on the NBT — boot lock, only a battery disconnect clears it. Restart only via the ZGW reset or
  the sleep cycle.

## Prerequisites

- Windows laptop, **HU Tool 2.6**.
- **USB stick**, formatted as **FAT32 with MBR** (not GPT).
- ENET cable for the later check; the patch itself runs only through the USB port in the car.

## Step by step (after issue #58)

1. In **HU Tool 2.6** under **Patching → NBT-SSH**, generate the file **`UPD01234.bin`**.
2. Format the USB stick as **FAT32 / MBR**.
3. Copy `UPD01234.bin` into the **root directory** of the stick.
4. Insert the stick into the **original USB port in the armrest**.
5. On iDrive: choose **Settings → Software update → Update software**.
6. **"Operation currently not available"** appears — this is **expected** here and does not mean failure.
7. **Leave the stick inserted** and let the car go to sleep (overnight in their case).
8. On the next access: connect the laptop over ENET and check the ports (see below). For them, **port 22 was still
   closed, port 31 open**.

> Background: issue [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) additionally mentions the tip to
> **restart the NBT with the stick inserted** instead of waiting for the sleep cycle. Whether the sleep cycle or the
> reboot is decisive is not conclusively settled — both aim at the same thing.
>
> **Restart only this way:** the ZGW reset (Tool32 job `STEUERGERAETE_RESET` on the HU SGBD = UDS `11 01`, see
> [src/idrive/reboot/README.md](../src/idrive/reboot/README.md)) or the sleep cycle. **Never `shutdown`/`reboot` from
> the root shell** — boot lock.

## Check

On the laptop in the ENET network:

```
python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json
```

(The baseline `baseline-before.json` comes from Phase 1 in [SSH-ACTIVATION.md](SSH-ACTIVATION.md); the comparison
shows exactly which port went from `closed` to `open`.) If the scan shows **port 31 = open** (or 22), log in — the NBT
runs an old OpenSSH (5.2), hence the legacy options and the **non-standard port**:

```
ssh -p 31 -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@169.254.199.99
```

After login, check briefly:

```
id        # expected: uid=0(root) gid=0(root)
```

That confirms SSH root. The root password is deliberately not stored in this repo (see "Credentials" in
[SSH-ACTIVATION.md](SSH-ACTIVATION.md)); the source is the community thread (supramkv).

> **Open point — closing port 31 again:** how to undo the BIN method and close port 31 again is **not** documented in
> #58. Method B's `steuern_ssh_deaktivieren` only applies if that job exists (unlikely on this firmware). Clarify
> before the test if leaving SSH open permanently is not acceptable.

## If it does not work

- Check the stick format (must be FAT32 **with MBR**, the file in the root directory, name `UPD…bin`).
- Wait longer / try a real reboot with the stick inserted (#49).
- Hard-disk NBT: reports say the BIN method does not work on a defective/differently structured NBT HDD.
- If it fails entirely: **FeatureInstaller / flashxcode** (method A in SSH-ACTIVATION.md).

## Afterwards (context only, outside the SSH test)

For the menu entry *ConnectedDrive → CarPlay / Android Auto*, #58 says you additionally need the **FA code 6NR** (besides
6NH), coded in E-Sys. That concerns the later CarPlay installation, not the SSH activation.
