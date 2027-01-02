#!/usr/bin/env python3


"""
  iproute2mac
  CLI wrapper for basic network utilities on Mac OS X.
  Homepage: https://github.com/brona/iproute2mac

  The MIT License (MIT)
  Copyright (c) 2015 Bronislav Robenek <brona@robenek.me>
"""

import argparse
import ctypes
import ipaddress
import signal
import struct
import subprocess
import sys

from iproute2mac import *


def warn_hidden_inet(netstat_out, inet_requested=True):
    """Warn when macOS omits Internet sockets from netstat without sudo."""
    if (
        not QUIET
        and inet_requested
        and os.geteuid() != 0
        and "Active Internet connections" not in netstat_out
    ):
        perror(
            "iproute2mac: macOS is hiding Internet sockets from netstat; "
            "run with sudo to see them."
        )


def parse_netstat(
    res,
    listening_only=False,
    show_all=False,
    resolve=False,
    only_tcp=False,
    only_udp=False,
    only_unix=False,
    only_raw=False,
    ipv4_only=False,
    ipv6_only=False,
):
    """
    Parse netstat output into structured socket information

    Args:
        res (str): Output from netstat command
        listening_only (bool): Show only listening sockets (ss -l)
        show_all (bool): Show both listening and non-listening sockets (ss -a)
        resolve (bool): Resolve hostnames
        only_tcp (bool): Show only TCP sockets
        only_udp (bool): Show only UDP sockets
        only_unix (bool): Show only Unix sockets
        only_raw (bool): Show only Raw sockets
        ipv4_only (bool): Show only IPv4 sockets
        ipv6_only (bool): Show only IPv6 sockets

    Returns:
        list: List of socket dictionaries
    """
    sockets = []
    inet_filter = only_tcp or only_udp or only_raw or ipv4_only or ipv6_only

    # Split by lines and skip header
    lines = res.strip().split("\n")

    is_inet = False
    for line in lines:
        if line.startswith(("Active", "Registered")):
            # netstat lists kernel events, kernel control modules etc. as well
            is_inet = "Internet connections" in line
            continue
        if not line or line.startswith(("Proto", "Address")):
            continue

        parts = line.split()
        if len(parts) < 5:
            continue

        is_unix = len(parts) >= 8 and parts[1] in (
            "stream",
            "dgram",
            "seqpacket",
        )
        if is_unix:
            if not only_unix and (inet_filter or not show_all):
                continue

            unix_types = {
                "stream": "u_str",
                "dgram": "u_dgr",
                "seqpacket": "u_seq",
            }
            proto = unix_types[parts[1]]
            conn = parts[5]
            path = parts[8] if len(parts) >= 9 else "*"
            state = "ESTAB" if conn != "0" else "UNCONN"
            if show_all:
                pass
            elif listening_only:
                if not (conn == "0" and path != "*"):
                    continue
            else:
                if conn == "0" and path != "*":
                    continue

            sockets.append(
                {
                    "netid": proto,
                    "state": state,
                    "recv_q": parts[2],
                    "send_q": parts[3],
                    "local_addr": path,
                    "local_port": "*",
                    "peer_addr": conn if conn != "0" else "*",
                    "peer_port": "*",
                }
            )
            continue

        # The flows of a multipath connection (tcp4/01) are listed as tcp4 too
        if (only_unix and not inet_filter) or not is_inet or "/" in parts[0]:
            continue

        proto = parts[0].lower()

        # Filter by protocol type
        if (only_tcp or only_udp or only_raw) and not (
            (only_tcp and proto.startswith("tcp"))
            or (only_udp and proto.startswith("udp"))
            or (only_raw and "raw" in proto)
        ):
            continue

        # Filter by IP version
        if ipv4_only and "4" not in proto:
            continue
        if ipv6_only and "6" not in proto:
            continue

        local = parts[3]
        peer = parts[4]

        # Split address and port
        local_addr, local_port = (
            local.rsplit(".", 1) if "." in local else (local, "*")
        )
        peer_addr, peer_port = (
            peer.rsplit(".", 1) if "." in peer else (peer, "*")
        )

        # Filter by state:
        if len(parts) >= 6:
            state = parts[-1]
        elif proto.startswith("udp"):
            state = "UNCONN"
        else:
            state = "UNKNOWN"

        if show_all:
            pass  # show everything for -a
        elif listening_only:
            # show LISTEN sockets (and bound UDP sockets) for -l
            is_bound_udp = proto.startswith("udp") and local_port != "*"
            if state != "LISTEN" and not is_bound_udp:
                continue
        else:
            # show non-listening sockets only by default (no flags)
            if state == "LISTEN":
                continue

        # Format state to match ss conventions
        if state == "ESTABLISHED":
            state = "ESTAB"
        elif state == "CLOSE_WAIT":
            state = "CLOSE-WAIT"

        socket = {
            "netid": proto,
            "state": state,
            "recv_q": parts[1],
            "send_q": parts[2],
            "local_addr": local_addr,
            "local_port": local_port,
            "peer_addr": peer_addr,
            "peer_port": peer_port,
        }

        sockets.append(socket)

    return sockets


# libproc, see <sys/proc_info.h>
PROC_PIDLISTFDS = 1
PROC_PIDFDSOCKETINFO = 3
PROX_FDTYPE_SOCKET = 2
SOCKET_FDINFO_SIZE = 792
PSI = 24  # struct socket_info in struct socket_fdinfo
SOI_SO, SOI_PROTOCOL, SOI_FAMILY, SOI_PROTO = 136, 156, 160, 240
INSI_FPORT, INSI_LPORT, INSI_VFLAG, INSI_FADDR, INSI_LADDR = 0, 4, 24, 32, 48
INI_IPV4 = 1


def socket_address(raw, ipv4):
    """Address of an in_sockinfo as ss prints it, * when unspecified."""
    if ipv4:
        addr = ipaddress.IPv4Address(raw[12:16])
    else:
        if raw[0] == 0xFE and raw[1] & 0xC0 == 0x80:
            # IPv6 KAME stack embeds the scope of a link-local address in it
            raw = raw[:2] + b"\0\0" + raw[4:]
        addr = ipaddress.IPv6Address(raw)
    return "*" if addr.is_unspecified else str(addr)


def socket_users():
    """Owners of the TCP and UDP sockets, by address: (netid family, local
    address, local port, peer address, peer port) -> one list of (name, pid,
    fd) per socket. The sockets of other users need root, as on Linux."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        listpids = libc.proc_listallpids
        pidinfo = libc.proc_pidinfo
        pidfdinfo = libc.proc_pidfdinfo
        procname = libc.proc_name
    except (OSError, AttributeError):
        return {}
    pidinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    pidfdinfo.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
    ]

    count = 1024
    while True:
        pids = (ctypes.c_int * count)()
        n = listpids(pids, ctypes.sizeof(pids))
        if n < count:
            break
        count *= 2
    sockets = {}
    info = ctypes.create_string_buffer(SOCKET_FDINFO_SIZE)
    for pid in pids[: max(n, 0)]:
        size = pidinfo(pid, PROC_PIDLISTFDS, 0, None, 0)
        if size <= 0:
            continue
        fds = ctypes.create_string_buffer(size)
        size = pidinfo(pid, PROC_PIDLISTFDS, 0, fds, size)
        name = None
        for off in range(0, max(size, 0) - 7, 8):
            fd, fdtype = struct.unpack_from("iI", fds, off)
            if fdtype != PROX_FDTYPE_SOCKET:
                continue
            if (
                pidfdinfo(
                    pid, fd, PROC_PIDFDSOCKETINFO, info, SOCKET_FDINFO_SIZE
                )
                < SOCKET_FDINFO_SIZE
            ):
                continue
            raw = info.raw
            (so,) = struct.unpack_from("Q", raw, PSI + SOI_SO)
            proto, family = struct.unpack_from("ii", raw, PSI + SOI_PROTOCOL)
            if family not in (2, 30) or proto not in (6, 17):
                continue
            base = PSI + SOI_PROTO
            fport, lport = struct.unpack_from("ii", raw, base + INSI_FPORT)
            ipv4 = family == 2 or raw[base + INSI_VFLAG] == INI_IPV4
            key = (
                ("tcp" if proto == 6 else "udp") + ("4" if ipv4 else "6"),
                socket_address(
                    raw[base + INSI_LADDR : base + INSI_LADDR + 16], ipv4
                ),
                str(socket_port(lport)),
                socket_address(
                    raw[base + INSI_FADDR : base + INSI_FADDR + 16], ipv4
                ),
                str(socket_port(fport)),
            )
            if name is None:
                buf = ctypes.create_string_buffer(256)
                procname(pid, buf, ctypes.sizeof(buf))
                name = buf.value.decode(errors="replace")
            sockets.setdefault(key, {}).setdefault(so, []).append(
                (name, pid, fd)
            )
    return {key: list(owners.values()) for key, owners in sockets.items()}


def socket_port(port):
    """A port of an in_sockinfo, stored in network order, * for none."""
    port = int.from_bytes(struct.pack("<H", port & 0xFFFF), "big")
    return port if port else "*"


def socket_key(socket):
    """The key of socket_users() for a socket of parse_netstat()."""

    def norm(addr):
        addr = addr.split("%")[0]
        try:
            addr = ipaddress.ip_address(addr)
        except ValueError:
            return addr
        return "*" if addr.is_unspecified else str(addr)

    netid = socket["netid"]
    netid = netid[:3] + ("6" if "6" in netid else "4")
    return (
        netid,
        norm(socket["local_addr"]),
        socket["local_port"],
        norm(socket["peer_addr"]),
        socket["peer_port"],
    )


def add_users(sockets):
    """Add the owners of each socket, as "ss -p" prints them."""
    users = socket_users()
    for socket in sockets:
        owners = users.get(socket_key(socket))
        if owners:
            socket["users"] = [
                {"name": name, "pid": pid, "fd": fd}
                for name, pid, fd in owners.pop(0)
            ]


def parse_filter(argv):
    """A predicate for the FILTER of ss: sport and dport compared with =, ==,
    eq, != or ne to [:PORT | PORT], joined by and. None if not supported."""
    if len(argv) == 1:
        argv = argv[0].split()
    tests = []
    argv = [a for a in argv if a not in ("and", "&&")]
    if not argv or len(argv) % 3:
        return None
    for i in range(0, len(argv), 3):
        what, op, value = argv[i : i + 3]
        if what not in ("sport", "dport") or op not in (
            "=",
            "==",
            "eq",
            "!=",
            "ne",
        ):
            return None
        if ":" in value:
            addr, port = value.rsplit(":", 1)
            if addr and addr not in ("*", "0.0.0.0", "::", "[::]"):
                return None
        else:
            port = value
        if not port.isdigit():
            return None
        field = "local_port" if what == "sport" else "peer_port"
        equal = op in ("=", "==", "eq")
        tests.append(lambda s, f=field, p=port, e=equal: (s[f] == p) == e)
    return lambda socket: all(test(socket) for test in tests)


def format_socket_line(socket, color, numeric=False):
    """
    Format a socket for display

    Args:
        socket (dict): Socket information dictionary
        color: Color scheme from get_color_scheme
        numeric (bool): Show numeric values only

    Returns:
        str: Formatted line for display
    """
    netid = socket["netid"]
    state = socket["state"]
    recv_q = socket["recv_q"]
    send_q = socket["send_q"]

    local = f"{socket['local_addr']}:{socket['local_port']}"
    peer = f"{socket['peer_addr']}:{socket['peer_port']}"

    # Color the output using master branch color scheme
    state_colored = colorize(
        color,
        (
            COLOR_OPERSTATE_UP
            if state in ("ESTAB", "LISTEN")
            else COLOR_OPERSTATE_DOWN
        ),
        state,
    )
    local_colored = colorize_ifname(color, local)
    peer_colored = colorize_inet(color, "inet", peer)

    line = f"{netid}\t{state_colored}\t{recv_q}\t{send_q}\t{local_colored}\t{peer_colored}"
    if "users" in socket:
        users = ",".join(
            f'("{u["name"]}",pid={u["pid"]},fd={u["fd"]})'
            for u in socket["users"]
        )
        line += f"\tusers:({users})"
    return line


def print_header(processes=False):
    """Print the table header"""
    print(
        f"Netid\tState\tRecv-Q\tSend-Q\tLocal Address:Port\tPeer Address:Port"
        + ("\tProcess" if processes else "")
    )


def do_summary():
    """
    Show socket statistics summary

    Returns:
        bool: Success or failure
    """
    try:
        res = subprocess.run([NETSTAT, "-s"], capture_output=True, text=True)
        if res.returncode != 0:
            perror("Cannot get socket statistics")
            return False

        # Just print netstat output for now
        print(res.stdout, end="")
        return True
    except Exception as e:
        perror(str(e))
        return False


def main(argv):
    """
    Main function for ss command

    Args:
        argv (list): Command line arguments

    Returns:
        bool: Success or failure
    """
    parser = argparse.ArgumentParser(
        prog="ss",
        description="Dump socket statistics (iproute2mac wrapper for netstat on macOS).",
        epilog=HELP_ADDENDUM,
        usage="ss [ OPTIONS ] [ FILTER ]",
    )
    parser.add_argument(
        "-V",
        "-v",
        "--version",
        action="version",
        version="iproute2mac, v" + VERSION,
    )
    parser.add_argument(
        "-n",
        "--numeric",
        action="store_true",
        help="Do not try to resolve service names.",
    )
    parser.add_argument(
        "-r",
        "--resolve",
        action="store_true",
        help="Try to resolve numeric address/ports.",
    )
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Display both listening and non-listening sockets.",
    )
    parser.add_argument(
        "-l",
        "--listening",
        action="store_true",
        help="Display only listening sockets.",
    )
    parser.add_argument(
        "-p",
        "--processes",
        action="store_true",
        help="Show process using socket.",
    )
    parser.add_argument(
        "-s",
        "--summary",
        action="store_true",
        help="Print summary statistics.",
    )
    parser.add_argument(
        "-4",
        "--ipv4",
        action="store_true",
        help="Display only IP version 4 sockets.",
    )
    parser.add_argument(
        "-6",
        "--ipv6",
        action="store_true",
        help="Display only IP version 6 sockets.",
    )
    parser.add_argument(
        "-t", "--tcp", action="store_true", help="Display TCP sockets."
    )
    parser.add_argument(
        "-u", "--udp", action="store_true", help="Display UDP sockets."
    )
    parser.add_argument(
        "-w", "--raw", action="store_true", help="Display RAW sockets."
    )
    parser.add_argument(
        "-x",
        "--unix",
        action="store_true",
        help="Display Unix domain sockets.",
    )
    parser.add_argument(
        "-H",
        "--no-header",
        action="store_true",
        help="Suppress header line.",
    )

    # iproute2mac specific options
    parser.add_argument(
        "-c",
        "--color",
        nargs="?",
        choices=["never", "always", "auto"],
        const="always",
        default="never",
        help="Colorize output (iproute2mac).",
    )
    parser.add_argument(
        "-j",
        "--json",
        action="store_true",
        help="Output in JSON format (iproute2mac).",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        dest="pretty_json",
        help="Pretty-print JSON output (iproute2mac).",
    )

    # filter positional arguments if any
    parser.add_argument(
        "filter",
        nargs=argparse.REMAINDER,
        help="FILTER := [ state STATE-FILTER ] [ EXPRESSION ]",
    )

    args = parser.parse_args(argv)

    keep = None
    if args.filter:
        keep = parse_filter(args.filter)
        if keep is None:
            perror(
                "iproute2mac: this FILTER for ss command is not yet implemented. Use available flags or netstat directly."
            )
            exit(1)

    if args.resolve:
        perror("iproute2mac: 'ss -r/--resolve' is not implemented")
        exit(255)

    # Get color scheme
    color_scheme = get_color_scheme(args.color, args.json)

    # Summary mode - show socket statistics
    if args.summary:
        return do_summary()

    # Run netstat with appropriate options, "-l" prints full IPv6 addresses
    cmd = [NETSTAT, "-nal"]

    # Execute command
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            out = (res.stderr + res.stdout).strip()
            if out == "":
                perror("Cannot get socket information")
            else:
                perror(out)
            return False
        netstat_out = res.stdout
    except Exception as e:
        perror(str(e))
        return False

    inet_requested = (
        not args.unix
        or args.tcp
        or args.udp
        or args.raw
        or args.ipv4
        or args.ipv6
    )
    warn_hidden_inet(netstat_out, inet_requested=inet_requested)

    # Parse socket info
    sockets = parse_netstat(
        netstat_out,
        listening_only=args.listening,
        show_all=args.all,
        resolve=args.resolve,
        only_tcp=args.tcp,
        only_udp=args.udp,
        only_unix=args.unix,
        only_raw=args.raw,
        ipv4_only=args.ipv4,
        ipv6_only=args.ipv6,
    )

    if keep is not None:
        sockets = [s for s in sockets if keep(s)]
    if args.processes:
        add_users(sockets)

    # JSON output
    if args.json:
        return json_dump(sockets, args.pretty_json)

    # Display results as table
    if not args.no_header:
        print_header(args.processes)

    for socket in sockets:
        print(format_socket_line(socket, color_scheme, numeric=args.numeric))

    return True


if __name__ == "__main__":
    # Match iproute2: exit silently on SIGPIPE (e.g. `ip route | head`)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    sys.exit(0 if main(sys.argv[1:]) else 1)
