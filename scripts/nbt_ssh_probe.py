#!/usr/bin/env python3
"""Non-destructive reconnaissance for SSH activation on an original BMW HU_NBT.

This is a read-only starting point for the plan in docs/SSH-ACTIVATION.md. It CHANGES NOTHING on the car:
no SecurityAccess (UDS 0x27), no write (0x2E), no routine (0x31), no reset (0x11). It only:

  1. discovers the gateway (ZGW) via the HSFZ identification broadcast (UDP, port 6811),
  2. opens the gateway's diagnostic port (TCP 6801) and sends a TesterPresent (UDS 3E 00) to the head unit
     (ECU 0x63) to prove the diagnostic channel works,
  3. scans a few TCP ports on the head unit (22 ssh, 23 telnet, 31 BMW debug/ssh) to show the current SSH state.

There is no public "status_ssh" UDS identifier for this firmware, so the TCP port scan in step 3 is the
authoritative check for whether SSH is open. The HSFZ framing mirrors src/idrive/reboot/nbt_reset.c and the
discovery in installer/nbt_aa_installer.py.

Usage:
    python3 scripts/nbt_ssh_probe.py                     # NBT at 169.254.199.99, discover the gateway
    python3 scripts/nbt_ssh_probe.py --nbt 169.254.199.99 --gateway 169.254.199.98
    python3 scripts/nbt_ssh_probe.py --ports 22,23,31    # override the scanned ports
    python3 scripts/nbt_ssh_probe.py --scan-gateway      # scan the SSH/debug ports on the gateway too
    python3 scripts/nbt_ssh_probe.py --json              # machine-readable output for comparison runs

Requires only the Python standard library.
"""

import argparse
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
PORT_NAMES = {22: "ssh", 23: "telnet", 31: "BMW debug/ssh"}


def discover_gateway(nbt_host, timeout=4.0):
    """Return the gateway (ZGW) IP via the HSFZ identification broadcast, or None.

    Picks the local interface facing the car, then broadcasts the 6-byte identification request to UDP 6811. The
    gateway answers from its own address with a payload containing DIAGADR/BMWMAC/BMWVIN. Mirrors find_gateway() in
    installer/nbt_aa_installer.py.
    """
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect((nbt_host, 9))  # no packet sent; only selects the interface toward the car
        local = probe.getsockname()[0]
        probe.close()
    except OSError as exc:
        print("  cannot find the local interface toward %s: %s" % (nbt_host, exc))
        return None

    bcast = "169.254.255.255" if local.startswith("169.254.") else "255.255.255.255"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((local, 0))
        # identification request: u32 length = 0, u16 control = 0x0011
        sock.sendto(struct.pack(">IH", 0, 0x0011), (bcast, HSFZ_DISC_PORT))
        sock.settimeout(timeout)
        while True:
            data, sender = sock.recvfrom(512)
            if len(data) >= 6 and b"DIAGADR" in data and sender[0] != nbt_host:
                return sender[0]
    except socket.timeout:
        return None
    except OSError as exc:
        print("  broadcast failed: %s" % exc)
        return None
    finally:
        sock.close()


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


def scan_ports(host, ports, timeout=2.0):
    """Return a dict {port: 'open'|'closed'|'filtered'} from a plain TCP connect scan. Read-only."""
    result = {}
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
            result[port] = "open"
        except ConnectionRefusedError:
            result[port] = "closed"
        except (socket.timeout, OSError):
            result[port] = "filtered"
        finally:
            sock.close()
    return result


def _fmt_scan(host, scan, ports):
    lines = []
    for port in ports:
        name = PORT_NAMES.get(port, "")
        lines.append("  port %-5d %-16s %s" % (port, "(%s)" % name if name else "", scan[port]))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Non-destructive SSH-activation recon for the original HU_NBT.")
    parser.add_argument("--nbt", default=DEFAULT_NBT, help="head unit IP (default %s)" % DEFAULT_NBT)
    parser.add_argument("--gateway", default=None, help="gateway (ZGW) IP; discovered via HSFZ if omitted")
    parser.add_argument("--ports", default=None, help="comma-separated TCP ports to scan (default 22,23,31)")
    parser.add_argument("--scan-gateway", action="store_true", help="scan the same SSH/debug ports on the gateway too")
    parser.add_argument("--no-diag", action="store_true", help="skip the HSFZ TesterPresent channel check")
    parser.add_argument("--json", action="store_true", help="print a machine-readable JSON report")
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
    nbt_scan = scan_ports(args.nbt, ports)
    gateway_scan = scan_ports(gateway, ports) if (args.scan_gateway and gateway) else None

    open_ssh = [p for p in ports if nbt_scan.get(p) == "open" and p in (22, 31)]
    ssh_open = bool(open_ssh)

    report = {
        "nbt": args.nbt,
        "gateway": gateway,
        "gateway_source": gateway_source if gateway else None,
        "ports": list(ports),
        "diag": diag,
        "nbt_scan": nbt_scan,
        "gateway_scan": gateway_scan,
        "ssh_open": ssh_open,
        "ssh_open_ports": open_ssh,
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print("NBT SSH probe - read-only, changes nothing on the car")
    print("head unit: %s" % args.nbt)

    print("\n[1] gateway discovery (HSFZ UDP %d)" % HSFZ_DISC_PORT)
    if gateway and gateway_source == "given":
        print("  using the given gateway %s" % gateway)
    else:
        print("  gateway: %s" % (gateway if gateway else "not found (pass --gateway <ip>)"))

    if not args.no_diag:
        print("\n[2] diagnostic channel (HSFZ TCP %d -> ECU 0x%02X)" % (HSFZ_DIAG_PORT, HU))
        print("  " + (diag["message"] if diag else "skipped: no gateway address"))

    print("\n[3] SSH/debug port scan on the head unit %s" % args.nbt)
    for line in _fmt_scan(args.nbt, nbt_scan, ports):
        print(line)

    if gateway_scan is not None:
        print("\n[3b] SSH/debug port scan on the gateway %s" % gateway)
        for line in _fmt_scan(gateway, gateway_scan, ports):
            print(line)

    print("\nresult: %s" % (
        "SSH appears OPEN on port(s) %s - try: ssh root@%s" % (
            ", ".join(str(p) for p in open_ssh), args.nbt)
        if ssh_open else
        "SSH still closed - follow docs/SSH-ACTIVATION.md (Tool32 / HU Tool 2.6 USB BIN / FeatureInstaller)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
