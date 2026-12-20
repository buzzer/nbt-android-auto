# QNX platform notes (2026-12-20)

Findings from an SSH session on the owner's own NBT (F11), reviewing QNX 6.5 as a platform (`pidin`, `pci -v`,
filesystem layout) before the 6WB/HUD investigation in
[PLAN-2026-12-20-QNX-MERGE-6WB-HUD.md](PLAN-2026-12-20-QNX-MERGE-6WB-HUD.md). Kept as a reference for later
sessions that need to know the hardware/platform, not a how-to.

## Hardware is dual-GPU, not single

`pci -v` on this unit shows **two** graphics controllers, not one:

- **Bus 0, device 2**: Intel Tunnel Creek integrated graphics (`8086:4108`) - the Atom-class SoC's own GPU,
  handles display scanout/2D/video decode. The `tunnelcreek/` graphics libraries (`libpvr2d.so`, `pvrsrv.so`,
  `screen-pvr2d.so`, `libWFDtunnelcreek.so`) belong to this path.
- **Bus 8, device 0**: a **discrete nVidia chip** (`10de:6f5`), reached over a Xilinx PCIe bridge on bus 7. This
  is real, separate hardware, not a leftover driver reference - it explains `libnvrmsys.so`, `libnvgpu.so`,
  `libnvblt.so`, `libwal_nvidia.so` and `devg-NVRmlite` existing alongside the Intel/PowerVR stack.

CPU: dual-core, QNX reports it as "Pentium Celeron Stepping 1" (an Atom/Bonnell-class quirk in QNX's CPUID
decoding) at a fixed 1296 MHz; `/dev/speedstep` is loaded but the car was pegged at max clock during this
session. 1 GB RAM, 431 MB free with the full stack running (HMI, navigation, media, speech, connectivity) -
comfortable headroom for a small added service.

## `WalServer` is the real compositor, not Photon

No `pwm`/`Photon`/`io-display` process exists on this image. The actual window/display abstraction is
`WalServer` (`/opt/sys/bin/WalServer`), which links both `libwal_nvidia.so` (the nVidia/EGL/GLESv2 3D path) and
the Tunnel Creek display stack (`libscreen.so.1`, `libWFDtunnelcreek.so`) - it bridges the discrete GPU's
rendering onto the Intel chip's display output. Photon itself is present on disk (`/usr/photon`) only as an
unused legacy artifact (e.g. inside a browser plugin path), not part of the active HMI.

## This project's own plugin is already loaded live in the HMI process

`/fs/sda1/opt/hmi/data/rw/Plugins/NbtAndroidAuto/libNbtAndroidAuto.so` and
`.../NbtAndroidAutoRT/slot-a/libNbtAndroidAutoMain.so` were already mapped into the running HMI process
(`NBTCarHUOne`) during this session, confirming this project's plugin mechanism is the one BMW's own HMI
natively provides for extensions (not a workaround) - and that it was already installed and working going into
this session.

## Filesystem

- `/fs/sda0` and `/fs/sda1` (QNX6-FS, transactional/copy-on-write, designed for power-loss safety) hold this
  project's own files and most of the system - a stronger safety margin against flash corruption on sudden power
  loss than a plain FAT/ext-style filesystem would give.
- Root's `$HOME` is `/dev/shmem` (QNX's shared-memory namespace, RAM-backed, wiped every reboot) - nothing placed
  there survives a restart. See `docs/SSH-ACTIVATION.md` for what this means for SSH keys.
- `/etc/ssh/` looked read-only on a first `cp` attempt despite writable-looking permission bits - it is actually
  on the persistent `/fs/sda0t179` partition, just mounted read-only as policy; `mount -u -o rw /fs/sda0` makes it
  writable (see `docs/SSH-ACTIVATION.md` for the full, car-tested procedure and the factory key found there).

## QNX 6.5 itself

Confirmed end-of-life since 2022-12-31 per BlackBerry/QNX's own lifecycle table - no further CVE fixes for the
OS. This specific image's build date is `2013/07/12`, newer than the bare 6.5.0 base (2010) but still part of
the same EOL line. Not a blocker for this project's purposes (closed network, limited scope), but worth knowing
before assuming any security fix will ever land upstream in QNX itself.

## Commands used

```sh
pidin                      # process/thread list
pidin info                 # CPU, RAM, boot time
pidin mem -p <pid>          # a process's mapped libraries (its effective "ldd")
pidin fd -p <pid>           # a process's open files/devices, and (oddly) the whole shared-library table
pci -v                      # PCI device list, confirmed both GPUs this way
df / mount                  # filesystem layout and mount points
```
