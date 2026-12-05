#!/usr/bin/env python3
"""Read-only backup and inspection of the original BMW HU_NBT's own data over SSH.

Companion to scripts/nbt_ssh_probe.py and the plan in docs/SSH-ACTIVATION.md. It downloads, verifies and checksums the
files under a directory on the head unit (default /var/opt/hmi/data/rw/) WITHOUT changing anything on the car:

  - no writes, no deletes, no chmod, no reset; only `ls`, `cat` (and `id`/`uname` for a short inspection header),
  - binary-safe reads via SSH exec + `cat` (the NBT has no working SFTP subsystem, and on-device `tar` fails on a
    missing libbz2.so.1 - see issue #58), so plain `cat` is used, exactly as the installer does for read-back,
  - each file is read twice and compared, SHA-256 is recorded, and a manifest.json is written next to the files.

This matches the verified file-level backup from issue #58 (55 files, ~990 KB). It is a file-level backup, NOT a full
disk or firmware image. SSH on the original NBT typically lives on port 31 with the legacy OpenSSH 5.2, hence the
defaults below.

Usage:
    python3 scripts/nbt_data_backup.py                       # root@169.254.199.99:31, backs up /var/opt/hmi/data/rw/
    python3 scripts/nbt_data_backup.py --list-only           # just survey files and sizes, download nothing
    python3 scripts/nbt_data_backup.py --out ./nbt-backup    # choose the output directory
    python3 scripts/nbt_data_backup.py --remote-dir /var/opt/hmi/data/rw/NbtAndroidAutoRT

The password is read from --password, else the NBT_SSH_PASSWORD env var, else an interactive prompt. Needs paramiko
3.x (the NBT only offers ssh-rsa): pip install "paramiko>=3.4,<4".
"""

import argparse
import datetime
import getpass
import hashlib
import json
import os
import sys
import time

DEFAULT_HOST = "169.254.199.99"
DEFAULT_PORT = 31  # the HU Tool USB method opens port 31, not 22 (issue #58)
DEFAULT_USER = "root"
DEFAULT_REMOTE_DIR = "/var/opt/hmi/data/rw/"
DEFAULT_MAX_FILE_MB = 128


def shquote(path):
    """Quote a path for a POSIX shell (single quotes, with embedded quotes escaped)."""
    return "'" + path.replace("'", "'\\''") + "'"


class NbtSsh:
    """A thin, read-only SSH wrapper mirroring the installer's connection and exec logic (Nbt in
    installer/nbt_aa_installer.py), but it never writes to the car."""

    def __init__(self, host, port, user, password):
        import paramiko  # lazy, so --help works without paramiko installed
        self._paramiko = paramiko
        self.client = paramiko.SSHClient()
        # A direct ENET cable to the car; the host key cannot be pre-known. It is printed for the record.
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.client.connect(host, port=port, username=user, password=password,
                                look_for_keys=False, allow_agent=False,
                                timeout=20, banner_timeout=60, auth_timeout=60)
        except paramiko.AuthenticationException:
            raise SystemExit("Login failed: wrong user or password.")
        except paramiko.SSHException as exc:
            if "host key" in str(exc).lower():
                raise SystemExit('The NBT only offers ssh-rsa host keys, which paramiko %s no longer supports. '
                                 'Use paramiko 3.x: pip install "paramiko>=3.4,<4"' % paramiko.__version__)
            raise SystemExit("SSH error: %s" % exc)
        except OSError as exc:
            raise SystemExit("No connection to %s:%d (%s). Cable, IP address and ignition on?" % (host, port, exc))
        key = self.client.get_transport().get_remote_server_key()
        print("SSH %s@%s:%d  host key %s %s"
              % (user, host, port, key.get_name(), hashlib.sha256(key.asbytes()).hexdigest()[:32]))
        self.client.get_transport().set_keepalive(15)

    def close(self):
        self.client.close()

    def run(self, command, timeout=120, check=True):
        """Run a command, return (exit_code, stdout_bytes, stderr_bytes). Binary-safe."""
        channel = self.client.get_transport().open_session(timeout=20)
        channel.settimeout(timeout)
        channel.exec_command(command)
        channel.shutdown_write()
        out, err = bytearray(), bytearray()
        deadline = time.monotonic() + timeout
        while True:
            while channel.recv_ready():
                out.extend(channel.recv(65536))
            while channel.recv_stderr_ready():
                err.extend(channel.recv_stderr(65536))
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            if time.monotonic() > deadline:
                channel.close()
                raise SystemExit("Timeout: " + command)
            time.sleep(0.02)
        code = channel.recv_exit_status()
        channel.close()
        if check and code != 0:
            raise SystemExit("Command failed (%d): %s\n%s" % (code, command, (err or out).decode("utf-8", "replace")))
        return code, bytes(out), bytes(err)


def inspect(nbt):
    """Print a short, read-only inspection header (who am I, which OS). Harmless reads only."""
    print("\n[inspect] head unit identity (read-only)")
    for label, cmd in (("id", "id"), ("uname", "uname -a")):
        code, out, err = nbt.run(cmd, check=False)
        text = (out or err).decode("utf-8", "replace").strip()
        print("  %-6s %s" % (label + ":", text if text else "(no output, exit %d)" % code))


def list_files(nbt, remote_dir):
    """Recursively list regular files under remote_dir using `ls` only (the NBT build may lack `find`).

    Returns a sorted list of absolute file paths. Directories are detected by the trailing slash that `ls -p` adds.
    Filenames containing newlines are not supported (unexpected for HMI data).
    """
    files = []
    stack = [remote_dir.rstrip("/") or "/"]
    seen = set()
    while stack:
        directory = stack.pop()
        if directory in seen:
            continue
        seen.add(directory)
        code, out, err = nbt.run("ls -1ap -- %s" % shquote(directory + "/"), check=False)
        if code != 0:
            print("  warning: cannot list %s (%s)" % (directory, err.decode("utf-8", "replace").strip()))
            continue
        for name in out.decode("utf-8", "replace").splitlines():
            if not name or name in ("./", "../"):
                continue
            full = directory + "/" + name.rstrip("/")
            if name.endswith("/"):
                stack.append(full)
            else:
                files.append(full)
    return sorted(files)


def remote_size(nbt, path):
    """Return the byte size of a remote file via `wc -c`, or None if it cannot be read."""
    code, out, _ = nbt.run("wc -c < %s" % shquote(path), check=False)
    if code != 0:
        return None
    try:
        return int(out.decode("ascii", "replace").strip().split()[0])
    except (ValueError, IndexError):
        return None


def backup(nbt, remote_dir, out_dir, max_file_bytes, verify, list_only):
    files = list_files(nbt, remote_dir)
    base = remote_dir.rstrip("/")
    print("\n[backup] %d files under %s" % (len(files), remote_dir))

    manifest = []
    total = 0
    ok = 0
    for path in files:
        size = remote_size(nbt, path)
        rel = path[len(base):].lstrip("/") if path.startswith(base) else path.lstrip("/")
        if list_only:
            print("  %10s  %s" % ("?" if size is None else size, rel))
            manifest.append({"path": rel, "size": size})
            continue
        if size is not None and size > max_file_bytes:
            print("  SKIP (%d bytes > limit) %s" % (size, rel))
            manifest.append({"path": rel, "size": size, "skipped": "over size limit"})
            continue

        _, data, _ = nbt.run("cat -- %s" % shquote(path))
        digest = hashlib.sha256(data).hexdigest()
        verified = None
        if verify:
            _, data2, _ = nbt.run("cat -- %s" % shquote(path))
            verified = data2 == data
            if not verified:
                print("  WARN re-read differs: %s" % rel)

        dest = os.path.join(out_dir, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
        total += len(data)
        ok += 1
        entry = {"path": rel, "size": len(data), "sha256": digest}
        if verified is not None:
            entry["verified"] = verified
        manifest.append(entry)
        print("  %10d  %-7s %s" % (len(data), "ok" if verified or not verify else "DIFF", rel))

    os.makedirs(out_dir, exist_ok=True)
    report = {
        "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "remote_dir": remote_dir,
        "file_count": len(files),
        "downloaded": ok,
        "total_bytes": total,
        "verify": verify,
        "files": manifest,
    }
    manifest_path = os.path.join(out_dir, "manifest.json")
    if not list_only:
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, sort_keys=False)
    return report, manifest_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only SSH backup/inspection of the NBT's own data.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="head unit IP (default %s)" % DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="SSH port (default %d)" % DEFAULT_PORT)
    parser.add_argument("--user", default=DEFAULT_USER, help="SSH user (default %s)" % DEFAULT_USER)
    parser.add_argument("--password", default=None, help="SSH password (else $NBT_SSH_PASSWORD, else a prompt)")
    parser.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR, help="directory to back up (default %s)"
                        % DEFAULT_REMOTE_DIR)
    parser.add_argument("--out", default=None, help="output directory (default ./nbt-backup-<timestamp>)")
    parser.add_argument("--max-file-mb", type=float, default=DEFAULT_MAX_FILE_MB,
                        help="skip files larger than this (default %d MB)" % DEFAULT_MAX_FILE_MB)
    parser.add_argument("--no-verify", action="store_true", help="do not re-read each file to compare")
    parser.add_argument("--list-only", action="store_true", help="survey files and sizes, download nothing")
    parser.add_argument("--no-inspect", action="store_true", help="skip the id/uname inspection header")
    args = parser.parse_args(argv)

    password = args.password or os.environ.get("NBT_SSH_PASSWORD")
    if not password and not args.list_only:
        password = getpass.getpass("NBT root password: ")
    elif not password:
        # list-only still needs to authenticate; prompt as well
        password = getpass.getpass("NBT root password: ")

    out_dir = args.out or ("nbt-backup-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))

    print("NBT data backup - read-only, changes nothing on the car")
    print("target: %s@%s:%d  remote dir: %s" % (args.user, args.host, args.port, args.remote_dir))
    if not args.list_only:
        print("output: %s" % os.path.abspath(out_dir))

    nbt = NbtSsh(args.host, args.port, args.user, password)
    try:
        if not args.no_inspect:
            inspect(nbt)
        report, manifest_path = backup(nbt, args.remote_dir, out_dir,
                                       int(args.max_file_mb * 1024 * 1024),
                                       verify=not args.no_verify, list_only=args.list_only)
    finally:
        nbt.close()

    if args.list_only:
        print("\nLIST: %d files under %s (nothing downloaded)" % (report["file_count"], args.remote_dir))
    else:
        print("\nBACKUP OK: %d/%d files; %d bytes -> %s"
              % (report["downloaded"], report["file_count"], report["total_bytes"], os.path.abspath(out_dir)))
        print("manifest: %s" % os.path.abspath(manifest_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
