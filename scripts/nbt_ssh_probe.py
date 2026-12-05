#!/usr/bin/env python3
"""Non-destructive reconnaissance for SSH activation on an original BMW HU_NBT.

This is a read-only starting point for the plan in docs/SSH-ACTIVATION.md. It CHANGES NOTHING on the car:
no SecurityAccess (UDS 0x27), no write (0x2E), no routine (0x31), no reset (0x11). It only:

  1. discovers the gateway (ZGW) via the HSFZ identification broadcast (UDP, port 6811),
  2. opens the gateway's diagnostic port (TCP 6801) and sends a TesterPresent (UDS 3E 00) to the head unit
     (ECU 0x63) to prove the diagnostic channel works,
  3. scans a few TCP ports on the head unit (22 ssh, 23 telnet, 31 BMW debug/ssh) to show the current SSH state, and
     reads the SSH banner of any open port (read-only: it sends nothing) to confirm it really is sshd.

There is no public "status_ssh" UDS identifier for this firmware, so the TCP port scan in step 3 is the
authoritative check for whether SSH is open. The HSFZ framing mirrors src/idrive/reboot/nbt_reset.c and the
discovery in installer/nbt_aa_installer.py.

Close Tool32 / E-Sys / ISTA before running this: only one diagnostic client may use the gateway port 6801 at a time.

Save a baseline before any activation attempt and compare after each attempt:
    python3 scripts/nbt_ssh_probe.py --json --out baseline-before.json
    python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json

Exit code: 0 = SSH open, 1 = SSH closed (NBT reachable), 2 = NBT unreachable, 3 = diagnostic channel failed.

Usage:
    python3 scripts/nbt_ssh_probe.py                     # NBT at 169.254.199.99, discover the gateway
    python3 scripts/nbt_ssh_probe.py --nbt 169.254.199.99 --gateway 169.254.199.98
    python3 scripts/nbt_ssh_probe.py --ports 22,23,31    # override the scanned ports
    python3 scripts/nbt_ssh_probe.py --scan-gateway      # scan the SSH/debug ports on the gateway too
    python3 scripts/nbt_ssh_probe.py --no-banner         # do not read banners of open ports

Requires only the Python standard library.
"""

import argparse
import datetime
import errno as errno_mod
import json
import socket
import struct
import sys

TESTER = 0xF4          # the diagnostic tester address used in HSFZ payloads
HU = 0x63              # the head unit ECU address
HSFZ_DIAG_PORT = 6801  # TCP, diagnostic messages through the gateway
HSFZ_DISC_PORT = 6811  # UDP, vehicle identification broadcast
DEFAULT_NBT = "169.254.199.99"
DEFAULT_PORTS = (22, 23, 31)
SSH_PORTS = (22, 31)   # ports where open SSH counts as "SSH is up"
PORT_NAMES = {22: "ssh", 23: "telnet", 31: "BMW debug/ssh"}
SCHEMA = 1


def discover_gateway(nbt_host, timeout=4.0):
    """Return the gateway (ZGW) IP via the HSFZ identification broadcast, or None.

    Picks the local interface facing the car, then broadcasts the 6-byte identification request to UDP 6811. The
    gateway answers from its own address with a payload containing DIAGADR/BMWMAC/BMWVIN. Mirrors find_gateway() in
    installer/nbt_aa_installer.py: a single overall deadline (not one per stray packet) and a fallback to the global
    broadcast address, as in src/idrive/reboot/nbt_reset.c.
    """
    import time
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect((nbt_host, 9))  # no packet sent; only selects the interface toward the car
        local = probe.getsockname()[0]
        probe.close()
    except OSError as exc:
        print("  cannot find the local interface toward %s: %s" % (nbt_host, exc))
        return None

    targets = ["169.254.255.255", "255.255.255.255"] if local.startswith("169.254.") else ["255.255.255.255"]
    for bcast in targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind((local, 0))
            # identification request: u32 length = 0, u16 control = 0x0011
            sock.sendto(struct.pack(">IH", 0, 0x0011), (bcast, HSFZ_DISC_PORT))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                sock.settimeout(max(0.1, deadline - time.monotonic()))
                try:
                    data, sender = sock.recvfrom(512)
                except socket.timeout:
                    break
                if len(data) >= 6 and b"DIAGADR" in data and sender[0] != nbt_host:
                    return sender[0]
        except OSError as exc:
            print("  broadcast to %s failed: %s" % (bcast, exc))
        finally:
            sock.close()
    return None


def _recv_exact(sock, n):
    """Read exactly n bytes from a blocking socket, or return None on close/timeout."""
    buf = b""
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except socket.timeout:
            return None
        if not chunk:
            return None
        buf += chunk
    return buf


def tester_present(gateway, timeout=5.0):
    """Send UDS TesterPresent (3E 00) to the head unit through the gateway.

    Read-only: TesterPresent asks nothing and changes nothing. A positive response (7E) confirms the HSFZ diagnostic
    channel to ECU 0x63 is alive. Frame layout matches nbt_reset.c. Returns a dict {result, message}.
    """
    uds = bytes([0x3E, 0x00])
    payload = bytes([TESTER, HU]) + uds
    frame = struct.pack(">IH", len(payload), 0x0001) + payload
    try:
        sock = socket.create_connection((gateway, HSFZ_DIAG_PORT), timeout=timeout)
    except OSError as exc:
        return {"result": "no_connect", "message": "cannot connect to %s:%d (%s)" % (gateway, HSFZ_DIAG_PORT, exc)}
    try:
        sock.settimeout(timeout)
        sock.sendall(frame)
        for _ in range(8):
            hdr = _recv_exact(sock, 6)
            if hdr is None:
                return {"result": "no_answer", "message": "no answer from the gateway"}
            length, ctrl = struct.unpack(">IH", hdr)
            if length < 2 or length > 4096:
                return {"result": "bad_frame", "message": "unexpected frame length %d" % length}
            body = _recv_exact(sock, length)
            if body is None:
                return {"result": "bad_frame", "message": "short frame"}
            if ctrl == 0x0002:  # the gateway's ack of our request
                continue
            resp = body[2:]  # skip source/target addresses
            if resp[:1] == b"\x7e":
                return {"result": "ok", "message": "OK (TesterPresent answered 7E) -> HSFZ to ECU 0x63 works"}
            if resp[:2] == b"\x7f\x3e" and resp[2:3] == b"\x78":  # responsePending
                continue
            return {"result": "uds_error", "message": "unexpected UDS response %s" % resp.hex(" ")}
        return {"result": "no_answer", "message": "no final answer"}
    finally:
        sock.close()


def read_banner(host, port, timeout=3.0):
    """Read a server's greeting line without sending anything. sshd sends its banner first, so this is read-only.

    Returns the first line (str) or None. The NBT's sshd greets with 'SSH-2.0-OpenSSH_5.2 QNX_Secure_Shell' (#58).
    """
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return None
    try:
        sock.settimeout(timeout)
        data = b""
        while b"\n" not in data and len(data) < 255:
            try:
                chunk = sock.recv(64)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
        text = data.decode("latin-1", "replace").strip()
        return text or None
    finally:
        sock.close()


def scan_ports(host, ports, timeout=2.0, banner=True):
    """Return {port: {state, errno, banner}} from a plain TCP connect scan. Read-only.

    state is 'open', 'closed' (refused), 'timeout' or 'unreachable' (no route / net down). 'unreachable' means the
    host itself cannot be reached, which is a network-setup problem, not evidence about the SSH state.
    """
    result = {}
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        entry = {"state": "closed", "errno": None, "banner": None}
        try:
            sock.connect((host, port))
            entry["state"] = "open"
        except ConnectionRefusedError:
            entry["state"] = "closed"
        except socket.timeout:
            entry["state"] = "timeout"
        except OSError as exc:
            entry["errno"] = exc.errno
            if exc.errno in (errno_mod.EHOSTUNREACH, errno_mod.ENETUNREACH, errno_mod.EHOSTDOWN):
                entry["state"] = "unreachable"
            else:
                entry["state"] = "timeout"
        finally:
            sock.close()
        if entry["state"] == "open" and banner:
            entry["banner"] = read_banner(host, port)
        result[port] = entry
    return result


def host_reachable(scan):
    """True if any port gave a definite answer (open or refused), i.e. the host is on the network."""
    return any(e["state"] in ("open", "closed") for e in scan.values())


def ssh_open_ports(scan):
    """List of SSH ports that are open and, if a banner was read, look like SSH."""
    found = []
    for port in SSH_PORTS:
        entry = scan.get(port)
        if not entry or entry["state"] != "open":
            continue
        if entry["banner"] is None or entry["banner"].startswith("SSH-"):
            found.append(port)
    return found


def _fmt_scan(scan, ports):
    lines = []
    for port in ports:
        name = PORT_NAMES.get(port, "")
        entry = scan[port]
        extra = ""
        if entry["banner"]:
            extra = "  %s" % entry["banner"]
        elif entry["errno"]:
            extra = "  (errno %d)" % entry["errno"]
        lines.append("  port %-5d %-16s %s%s" % (port, "(%s)" % name if name else "", entry["state"], extra))
    return lines


def compare_reports(old, new):
    """Return a list of human-readable lines describing what changed between two JSON reports."""
    lines = []
    old_scan = old.get("nbt_scan", {})
    new_scan = new.get("nbt_scan", {})
    for port in sorted(set(old_scan) | set(new_scan), key=int):
        o = old_scan.get(port, {})
        n = new_scan.get(port, {})
        os_, ns = o.get("state"), n.get("state")
        if os_ != ns or (o.get("banner") != n.get("banner")):
            ob, nb = o.get("banner") or "", n.get("banner") or ""
            tail = (" (%s)" % nb) if nb else ""
            lines.append("  port %s: %s -> %s%s" % (port, os_, ns, tail))
    if old.get("ssh_open") != new.get("ssh_open"):
        lines.append("  SSH state: %s -> %s" % (old.get("ssh_open"), new.get("ssh_open")))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Non-destructive SSH-activation recon for the original HU_NBT.")
    parser.add_argument("--nbt", default=DEFAULT_NBT, help="head unit IP (default %s)" % DEFAULT_NBT)
    parser.add_argument("--gateway", default=None, help="gateway (ZGW) IP; discovered via HSFZ if omitted")
    parser.add_argument("--ports", default=None, help="comma-separated TCP ports to scan (default 22,23,31)")
    parser.add_argument("--scan-gateway", action="store_true", help="scan the same SSH/debug ports on the gateway too")
    parser.add_argument("--no-diag", action="store_true", help="skip the HSFZ TesterPresent channel check")
    parser.add_argument("--no-banner", action="store_true", help="do not read the SSH banner of open ports")
    parser.add_argument("--json", action="store_true", help="print a machine-readable JSON report")
    parser.add_argument("--out", default=None, help="also write the JSON report to this file")
    parser.add_argument("--compare", default=None, help="compare against a previously saved JSON report and show diffs")
    args = parser.parse_args(argv)

    ports = DEFAULT_PORTS
    if args.ports:
        try:
            ports = tuple(int(p) for p in args.ports.split(",") if p.strip())
        except ValueError:
            parser.error("--ports must be a comma-separated list of integers")

    # gateway discovery
    if args.gateway:
        gateway, gateway_source = args.gateway, "given"
    else:
        gateway, gateway_source = discover_gateway(args.nbt), "discovered"

    # diagnostic channel check
    diag = None
    if not args.no_diag and gateway:
        diag = tester_present(gateway)

    # port scans
    banner = not args.no_banner
    nbt_scan = scan_ports(args.nbt, ports, banner=banner)
    gateway_scan = scan_ports(gateway, ports, banner=banner) if (args.scan_gateway and gateway) else None

    reachable = host_reachable(nbt_scan)
    open_ssh = ssh_open_ports(nbt_scan)
    ssh_open = bool(open_ssh)

    report = {
        "schema": SCHEMA,
        "timestamp": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "nbt": args.nbt,
        "gateway": gateway,
        "gateway_source": gateway_source if gateway else None,
        "ports": list(ports),
        "diag": diag,
        "nbt_reachable": reachable,
        "nbt_scan": {str(p): nbt_scan[p] for p in ports},
        "gateway_scan": {str(p): gateway_scan[p] for p in ports} if gateway_scan else None,
        "ssh_open": ssh_open,
        "ssh_open_ports": open_ssh,
    }

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("NBT SSH probe - read-only, changes nothing on the car")
        print("head unit: %s   %s" % (args.nbt, report["timestamp"]))

        print("\n[1] gateway discovery (HSFZ UDP %d)" % HSFZ_DISC_PORT)
        if gateway and gateway_source == "given":
            print("  using the given gateway %s" % gateway)
        else:
            print("  gateway: %s" % (gateway if gateway else "not found (pass --gateway <ip>)"))

        if not args.no_diag:
            print("\n[2] diagnostic channel (HSFZ TCP %d -> ECU 0x%02X)" % (HSFZ_DIAG_PORT, HU))
            print("  " + (diag["message"] if diag else "skipped: no gateway address"))

        print("\n[3] SSH/debug port scan on the head unit %s" % args.nbt)
        for line in _fmt_scan(nbt_scan, ports):
            print(line)
        if not reachable:
            print("  NOTE: the head unit did not answer on any port - this is a network-setup problem")
            print("        (cable, IP, one Ethernet adapter, no VPN), not evidence that SSH is closed.")

        if gateway_scan is not None:
            print("\n[3b] SSH/debug port scan on the gateway %s" % gateway)
            for line in _fmt_scan(gateway_scan, ports):
                print(line)

        if ssh_open:
            print("\nresult: SSH appears OPEN on port(s) %s" % ", ".join(str(p) for p in open_ssh))
            for p in open_ssh:
                print("  try: ssh -p %d -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@%s" % (p, args.nbt))
        elif not reachable:
            print("\nresult: NBT UNREACHABLE - fix the network first, then re-run")
        else:
            print("\nresult: SSH still closed - follow docs/SSH-ACTIVATION.md "
                  "(Tool32 / HU Tool 2.6 USB BIN / FeatureInstaller / UART)")

    if args.compare:
        try:
            with open(args.compare, encoding="utf-8") as fh:
                old = json.load(fh)
        except (OSError, ValueError) as exc:
            print("\n[compare] cannot read %s (%s)" % (args.compare, exc))
        else:
            diffs = compare_reports(old, report)
            print("\n[compare] against %s (%s):" % (args.compare, old.get("timestamp", "?")))
            print("\n".join(diffs) if diffs else "  no change")

    if not reachable:
        return 2
    if ssh_open:
        return 0
    if diag and diag["result"] != "ok":
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
