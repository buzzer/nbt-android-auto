#!/usr/bin/env python3
"""Read-only backup and inspection of the original BMW HU_NBT's own data over SSH.

Companion to scripts/nbt_ssh_probe.py and the plan in docs/SSH-ACTIVATION.md. It downloads, verifies and checksums the
files under a directory on the head unit (default /var/opt/hmi/data/rw/) WITHOUT changing anything on the car:

  - no writes, no deletes, no chmod, no reset; only `ls`, `cat`, `wc`, `test` (and `id`/`uname` for a short header),
  - the exec wrapper enforces an allowlist of those commands, so a destructive command (e.g. shutdown) cannot run,
  - binary-safe reads via SSH exec + `cat` (the NBT has no working SFTP subsystem, and on-device `tar` fails on a
    missing libbz2.so.1 - see issue #58), streamed to disk chunk by chunk and hashed on the way,
  - each file's remote size (`wc -c`) is compared with the bytes received, and by default the file is read a second
    time and the two SHA-256 digests are compared; a manifest is written incrementally (manifest.jsonl) and as a
    summary (manifest.json).

Only regular files are read. Symlinks are recorded with their target but NOT followed; FIFOs, devices and sockets are
recorded and skipped (reading them could block). A single unreadable file no longer aborts the run - it is recorded
with its error and the backup continues.

This matches the verified file-level backup from issue #58 (55 files, ~990 KB). It is a file-level backup, NOT a full
disk or firmware image. SSH on the original NBT typically lives on port 31 with the legacy OpenSSH 5.2, hence the
defaults below.

Exit code: 0 = all regular files backed up and verified; 1 = some files failed/differed/were skipped;
2 = connection or authentication failure.

Usage:
    python3 scripts/nbt_data_backup.py                       # root@169.254.199.99:31, backs up /var/opt/hmi/data/rw/
    python3 scripts/nbt_data_backup.py --list-only           # just survey files and types, download nothing
    python3 scripts/nbt_data_backup.py --out ./nbt-backup    # choose the output directory
    python3 scripts/nbt_data_backup.py --resume --out ./nbt-backup   # skip files already ok in the manifest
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
DEFAULT_VERIFY = 2       # how many times each file is read (>=2 compares two independent reads)
DEFAULT_RETRIES = 2      # extra reads attempted when two reads disagree (file may be changing)
DEFAULT_IDLE_TIMEOUT = 30  # seconds without any new data before a transfer is considered stuck

# Only these commands may run on the car. Defense in depth: the backup never needs anything else, and this makes a
# destructive command (shutdown, rm, mv, chmod, ...) structurally impossible through this tool.
ALLOWED_COMMANDS = frozenset(("ls", "cat", "wc", "test", "id", "uname"))


def shquote(path):
    """Quote a path for a POSIX shell (single quotes, with embedded quotes escaped)."""
    return "'" + path.replace("'", "'\\''") + "'"


class NbtSsh:
    """A thin, read-only SSH wrapper mirroring the installer's connection and exec logic (Nbt in
    installer/nbt_aa_installer.py), but it never writes to the car and only runs allowlisted commands."""

    def __init__(self, host, port, user, password):
        import paramiko  # lazy, so --help works without paramiko installed
        self._paramiko = paramiko
        self.client = paramiko.SSHClient()
        # A direct ENET cable to the car; the host key cannot be pre-known. It is printed and recorded.
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.client.connect(host, port=port, username=user, password=password,
                                look_for_keys=False, allow_agent=False,
                                timeout=20, banner_timeout=60, auth_timeout=60)
        except paramiko.AuthenticationException:
            raise ConnectError("Login failed: wrong user or password.")
        except paramiko.SSHException as exc:
            if "host key" in str(exc).lower():
                raise ConnectError('The NBT only offers ssh-rsa host keys, which paramiko %s no longer supports. '
                                   'Use paramiko 3.x: pip install "paramiko>=3.4,<4"' % paramiko.__version__)
            raise ConnectError("SSH error: %s" % exc)
        except OSError as exc:
            raise ConnectError("No connection to %s:%d (%s). Cable, IP address and ignition on?" % (host, port, exc))
        key = self.client.get_transport().get_remote_server_key()
        self.hostkey_name = key.get_name()
        # OpenSSH-style fingerprint, full (not truncated), for the manifest and the record.
        import base64
        self.hostkey_fp = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        print("SSH %s@%s:%d  host key %s %s" % (user, host, port, self.hostkey_name, self.hostkey_fp))
        self.client.get_transport().set_keepalive(15)

    def close(self):
        self.client.close()

    @staticmethod
    def _check_allowed(command):
        head = command.lstrip().split(None, 1)[0] if command.strip() else ""
        if head not in ALLOWED_COMMANDS:
            raise ValueError("command not on the read-only allowlist: %r" % command)

    def run(self, command, timeout=120, check=True):
        """Run an allowlisted command, return (exit_code, stdout_bytes, stderr_bytes). Binary-safe."""
        self._check_allowed(command)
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
                raise TransferError("timeout running: " + command)
            time.sleep(0.02)
        code = channel.recv_exit_status()
        channel.close()
        if check and code != 0:
            raise TransferError("command failed (%d): %s\n%s"
                                % (code, command, (err or out).decode("utf-8", "replace")))
        return code, bytes(out), bytes(err)

    def cat_stream(self, path, sink, idle_timeout=DEFAULT_IDLE_TIMEOUT):
        """Stream `cat -- path` into the callable sink(bytes), returning (exit_code, total_bytes, stderr_bytes).

        The timeout is an IDLE timeout (no new data for idle_timeout seconds), not a total-duration cap, so a large
        file over the slow OpenSSH 5.2 link does not fail just because it takes a while."""
        self._check_allowed("cat")
        channel = self.client.get_transport().open_session(timeout=20)
        channel.settimeout(1.0)
        channel.exec_command("cat -- %s" % shquote(path))
        channel.shutdown_write()
        err = bytearray()
        total = 0
        last = time.monotonic()
        while True:
            progressed = False
            while channel.recv_ready():
                chunk = channel.recv(65536)
                if chunk:
                    sink(chunk)
                    total += len(chunk)
                    progressed = True
            while channel.recv_stderr_ready():
                err.extend(channel.recv_stderr(65536))
                progressed = True
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                break
            now = time.monotonic()
            if progressed:
                last = now
            elif now - last > idle_timeout:
                channel.close()
                raise TransferError("idle timeout (%ds) reading %s" % (idle_timeout, path))
            else:
                time.sleep(0.02)
        code = channel.recv_exit_status()
        channel.close()
        return code, total, bytes(err)


class ConnectError(Exception):
    """Connection or authentication failure (maps to exit code 2)."""


class TransferError(Exception):
    """A per-file or per-command failure that must not abort the whole run."""


def inspect(nbt):
    """Return a short, read-only inspection header (who am I, which OS). Harmless reads only."""
    header = {}
    print("\n[inspect] head unit identity (read-only)")
    for label, cmd in (("id", "id"), ("uname", "uname -a")):
        try:
            code, out, err = nbt.run(cmd, check=False)
            text = (out or err).decode("utf-8", "replace").strip()
        except TransferError as exc:
            text = "(error: %s)" % exc
        header[label] = text
        print("  %-6s %s" % (label + ":", text if text else "(no output)"))
    return header


def list_entries(nbt, remote_dir):
    """Recursively walk remote_dir with `ls` + `test`, classifying each entry by type.

    Returns a sorted list of dicts {path, kind, link_target}. kind is 'f' (regular file), 'l' (symlink, not followed),
    'o' (other: fifo/device/socket). Directories are recursed into but not returned. Uses only `ls` and `test`, so it
    works on the trimmed QNX build that has no `find`. Symlinks are never followed, so a symlink to a directory cannot
    cause a loop and a symlink to a file is not read.
    """
    entries = []
    stack = [remote_dir.rstrip("/") or "/"]
    seen = set()
    while stack:
        directory = stack.pop()
        if directory in seen:
            continue
        seen.add(directory)
        code, out, err = nbt.run("ls -1a -- %s" % shquote(directory + "/"), check=False)
        if code != 0:
            print("  warning: cannot list %s (%s)" % (directory, err.decode("utf-8", "replace").strip()))
            continue
        for name in out.decode("utf-8", "replace").splitlines():
            if not name or name in (".", ".."):
                continue
            full = directory + "/" + name
            # Guard (#21): a name that was not valid UTF-8 now contains U+FFFD, so it no longer matches the real bytes
            # on the device. Any `test`/`cat` we build from it would fail and the entry would look like a device file.
            # Flag it explicitly instead, so a non-UTF-8 name is visible in the output, not silently skipped.
            if "�" in name:
                entries.append({"path": full, "kind": "u", "link_target": ""})
                print("  warning: undecodable (non-UTF-8) name under %s: %r - skipped, not backed up"
                      % (directory, name))
                continue
            q = shquote(full)
            # One classifying read per entry. Symlink first (test -f follows the link, so we must ask -L first).
            if nbt.run("test -L %s" % q, check=False)[0] == 0:
                _, tgt, _ = nbt.run("ls -ld -- %s" % q, check=False)
                target = tgt.decode("utf-8", "replace").strip()
                target = target.split(" -> ", 1)[1] if " -> " in target else ""
                entries.append({"path": full, "kind": "l", "link_target": target})
            elif nbt.run("test -d %s" % q, check=False)[0] == 0:
                stack.append(full)
            elif nbt.run("test -f %s" % q, check=False)[0] == 0:
                entries.append({"path": full, "kind": "f", "link_target": ""})
            else:
                entries.append({"path": full, "kind": "o", "link_target": ""})
    return sorted(entries, key=lambda e: e["path"])


def remote_size(nbt, path):
    """Return the byte size of a remote file via `wc -c`, or None if it cannot be read."""
    code, out, _ = nbt.run("wc -c < %s" % shquote(path), check=False)
    if code != 0:
        return None
    try:
        return int(out.decode("ascii", "replace").strip().split()[0])
    except (ValueError, IndexError):
        return None


def _safe_rel(base, path):
    rel = path[len(base):].lstrip("/") if path.startswith(base) else path.lstrip("/")
    # Keep the manifest's original name but make a filesystem-safe destination (Windows forbids : ? * etc.).
    safe = "".join("_" if c in ':?*"<>|' else c for c in rel)
    return rel, safe


def _hash_file_remote(nbt, path, idle_timeout):
    """Read a remote file a second time, returning (exit_code, size, sha256_hex, stderr) without buffering it."""
    h = hashlib.sha256()
    code, size, err = nbt.cat_stream(path, h.update, idle_timeout)
    return code, size, h.hexdigest(), err


def backup_file(nbt, entry, base, out_dir, max_file_bytes, verify, retries, idle_timeout):
    """Back up one entry. Returns a manifest dict with a 'status' field; never raises for per-file problems."""
    path = entry["path"]
    rel, safe = _safe_rel(base, path)
    record = {"path": rel, "kind": entry["kind"]}
    if entry["kind"] == "l":
        record.update(status="symlink", link_target=entry["link_target"])
        print("  %10s  symlink  %s -> %s" % ("", rel, entry["link_target"]))
        return record
    if entry["kind"] == "u":
        record["status"] = "undecodable_name"
        print("  %10s  skip     %s (undecodable non-UTF-8 name)" % ("", rel))
        return record
    if entry["kind"] == "o":
        record["status"] = "not_regular"
        print("  %10s  skip     %s (not a regular file)" % ("", rel))
        return record

    size_remote = remote_size(nbt, path)
    record["size_remote"] = size_remote
    if size_remote is not None and size_remote > max_file_bytes:
        record["status"] = "skipped_too_large"
        print("  %10d  skip     %s (over %d-byte limit)" % (size_remote, rel, max_file_bytes))
        return record

    dest = os.path.join(out_dir, safe.replace("/", os.sep))
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    part = dest + ".part"
    h = hashlib.sha256()

    def sink(chunk):
        h.update(chunk)
        fh.write(chunk)

    try:
        with open(part, "wb") as fh:
            code, size_local, err = nbt.cat_stream(path, sink, idle_timeout)
    except TransferError as exc:
        record["status"] = "error"
        record["error"] = str(exc)
        print("  %10s  ERROR    %s (%s)" % ("", rel, exc))
        return record
    if code != 0:
        record["status"] = "error"
        record["error"] = err.decode("utf-8", "replace").strip() or ("cat exit %d" % code)
        print("  %10s  ERROR    %s (%s)" % ("", rel, record["error"]))
        try:
            os.remove(part)
        except OSError:
            pass
        return record

    digest = h.hexdigest()
    record["size_local"] = size_local
    record["sha256"] = digest
    record["reads"] = 1

    # Size cross-check against wc -c (catches a truncated read).
    if size_remote is not None and size_remote != size_local:
        record["status"] = "size_mismatch"
        print("  %10d  MISMATCH %s (wc -c said %s)" % (size_local, rel, size_remote))
        os.replace(part, dest)
        return record

    # Verify by reading again and comparing digests; retry a few times if they disagree (the HMI may be writing).
    verified = None
    if verify >= 2:
        attempts = 1 + max(0, retries)
        for attempt in range(attempts):
            code2, size2, digest2, _ = _hash_file_remote(nbt, path, idle_timeout)
            record["reads"] += 1
            if code2 == 0 and digest2 == digest:
                verified = True
                break
            verified = False
        if not verified:
            record["status"] = "diff"
            print("  %10d  DIFF     %s (re-read differs after %d reads)" % (size_local, rel, record["reads"]))
            os.replace(part, dest)
            return record

    os.replace(part, dest)
    record["status"] = "ok"
    record["verified"] = bool(verified) if verify >= 2 else None
    print("  %10d  ok       %s" % (size_local, rel))
    return record


def load_resume(out_dir):
    """Return a set of relative paths already marked 'ok' in an existing manifest.jsonl (for --resume)."""
    done = set()
    jsonl = os.path.join(out_dir, "manifest.jsonl")
    if os.path.exists(jsonl):
        with open(jsonl, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("status") == "ok":
                    done.add(rec.get("path"))
    return done


def backup(nbt, remote_dir, out_dir, max_file_bytes, verify, retries, idle_timeout, list_only, resume, header):
    entries = list_entries(nbt, remote_dir)
    base = remote_dir.rstrip("/")
    regular = [e for e in entries if e["kind"] == "f"]
    undecodable = [e for e in entries if e["kind"] == "u"]
    print("\n[%s] %d entries under %s (%d regular files)"
          % ("list" if list_only else "backup", len(entries), remote_dir, len(regular)))
    if undecodable:
        print("  WARNING: %d entr%s have an undecodable (non-UTF-8) name and cannot be backed up by this tool"
              % (len(undecodable), "y" if len(undecodable) == 1 else "ies"))

    if list_only:
        manifest = []
        for e in entries:
            rel, _ = _safe_rel(base, e["path"])
            size = remote_size(nbt, e["path"]) if e["kind"] == "f" else None
            kind = {"f": "file", "l": "link", "o": "other", "u": "undecodable"}[e["kind"]]
            extra = (" -> " + e["link_target"]) if e["kind"] == "l" else ""
            print("  %-6s %10s  %s%s" % (kind, "?" if size is None else size, rel, extra))
            manifest.append({"path": rel, "kind": e["kind"], "size_remote": size,
                             "link_target": e.get("link_target", "")})
        report = {"mode": "list", "remote_dir": remote_dir, "entry_count": len(entries),
                  "regular_files": len(regular), "entries": manifest}
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "listing.json"), "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2)
        return report, None

    os.makedirs(out_dir, exist_ok=True)
    done = load_resume(out_dir) if resume else set()
    jsonl_path = os.path.join(out_dir, "manifest.jsonl")
    manifest = []
    counts = {}
    total = 0
    # Append mode so --resume keeps earlier lines; rewrite from scratch otherwise.
    with open(jsonl_path, "a" if resume else "w", encoding="utf-8") as jsonl:
        for e in entries:
            rel, _ = _safe_rel(base, e["path"])
            if resume and rel in done and e["kind"] == "f":
                print("  %10s  skip     %s (already ok, --resume)" % ("", rel))
                counts["ok"] = counts.get("ok", 0) + 1
                continue
            record = backup_file(nbt, e, base, out_dir, max_file_bytes, verify, retries, idle_timeout)
            manifest.append(record)
            counts[record["status"]] = counts.get(record["status"], 0) + 1
            if record["status"] == "ok":
                total += record.get("size_local", 0)
            jsonl.write(json.dumps(record) + "\n")
            jsonl.flush()

    report = {
        "mode": "backup",
        "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "remote_dir": remote_dir,
        "host_identity": header,
        "hostkey": {"name": nbt.hostkey_name, "fingerprint": nbt.hostkey_fp},
        "entry_count": len(entries),
        "regular_files": len(regular),
        "status_counts": counts,
        "total_bytes": total,
        "verify": verify,
        "files": manifest,
    }
    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    return report, manifest_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only SSH backup/inspection of the NBT's own data.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="head unit IP (default %s)" % DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="SSH port (default %d)" % DEFAULT_PORT)
    parser.add_argument("--user", default=DEFAULT_USER, help="SSH user (default %s)" % DEFAULT_USER)
    parser.add_argument("--password", default=None,
                        help="SSH password (else $NBT_SSH_PASSWORD, else a prompt; avoid on the command line)")
    parser.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR, help="directory to back up (default %s)"
                        % DEFAULT_REMOTE_DIR)
    parser.add_argument("--out", default=None, help="output directory (default ./nbt-backup-<timestamp>)")
    parser.add_argument("--max-file-mb", type=float, default=DEFAULT_MAX_FILE_MB,
                        help="skip files larger than this (default %d MB)" % DEFAULT_MAX_FILE_MB)
    parser.add_argument("--verify", type=int, default=DEFAULT_VERIFY,
                        help="reads per file; >=2 compares two independent reads (default %d)" % DEFAULT_VERIFY)
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES,
                        help="extra reads when two reads disagree (default %d)" % DEFAULT_RETRIES)
    parser.add_argument("--idle-timeout", type=int, default=DEFAULT_IDLE_TIMEOUT,
                        help="seconds without data before a transfer is stuck (default %d)" % DEFAULT_IDLE_TIMEOUT)
    parser.add_argument("--list-only", action="store_true", help="survey files and types, download nothing")
    parser.add_argument("--resume", action="store_true", help="skip files already ok in --out/manifest.jsonl")
    parser.add_argument("--no-inspect", action="store_true", help="skip the id/uname inspection header")
    args = parser.parse_args(argv)

    password = args.password or os.environ.get("NBT_SSH_PASSWORD") or getpass.getpass("NBT root password: ")

    out_dir = args.out
    if out_dir is None and not args.list_only:
        out_dir = "nbt-backup-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

    print("NBT data backup - read-only, changes nothing on the car")
    print("target: %s@%s:%d  remote dir: %s" % (args.user, args.host, args.port, args.remote_dir))
    if out_dir:
        print("output: %s" % os.path.abspath(out_dir))

    try:
        nbt = NbtSsh(args.host, args.port, args.user, password)
    except ConnectError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        header = {} if args.no_inspect else inspect(nbt)
        report, manifest_path = backup(nbt, args.remote_dir, out_dir,
                                       int(args.max_file_mb * 1024 * 1024),
                                       args.verify, args.retries, args.idle_timeout,
                                       args.list_only, args.resume, header)
    finally:
        nbt.close()

    if args.list_only:
        print("\nLIST: %d entries (%d regular files) under %s (nothing downloaded)"
              % (report["entry_count"], report["regular_files"], args.remote_dir))
        return 0

    counts = report["status_counts"]
    ok = counts.get("ok", 0)
    print("\nsummary: " + ", ".join("%s=%d" % (k, v) for k, v in sorted(counts.items())))
    print("BACKUP: %d/%d regular files ok; %d bytes -> %s"
          % (ok, report["regular_files"], report["total_bytes"], os.path.abspath(out_dir)))
    print("manifest: %s" % os.path.abspath(manifest_path))
    # Exit 0 only when every regular file was backed up ok (vacuously true when there are none) and no entry had an
    # undecodable name that this tool could not reach.
    return 0 if ok == report["regular_files"] and counts.get("undecodable_name", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
