#!/usr/bin/env python3


"""
  iproute2mac
  CLI wrapper for basic network utilities on Mac OS X.
  Homepage: https://github.com/brona/iproute2mac

  The MIT License (MIT)
  Copyright (c) 2015 Bronislav Robenek <brona@robenek.me>
"""

import ipaddress
import os
import re
import signal
import socket
import subprocess
import sys

from iproute2mac import *


# Decode ifconfig output
def parse_ifconfig(res, af, address):
    return parse_ifconfig_links(
        res, af=af, address=address, sort_by_ifindex=True
    )


# "ip -s": show the statistics of the links
SHOW_STATS = 0


def link_stats():
    """{macOS name: stats64} of the links, with the counters macOS has."""
    res = subprocess.run([NETSTAT, "-ibdn"], capture_output=True, text=True)
    stats = {}
    # Name Mtu Network Address Ipkts Ierrs Ibytes Opkts Oerrs Obytes Coll Drop
    for row in res.stdout.splitlines()[1:]:
        cols = row.split()
        if len(cols) < 11 or not cols[2].startswith("<Link#"):
            continue
        try:
            ipkts, ierrs, ibytes, opkts, oerrs, obytes, coll, drop = [
                int(c) for c in cols[-8:]
            ]
        except ValueError:
            continue
        # a link that is down has a "*" after its name
        stats[cols[0].rstrip("*")] = {
            "rx": {"bytes": ibytes, "packets": ipkts, "errors": ierrs},
            "tx": {
                "bytes": obytes,
                "packets": opkts,
                "errors": oerrs,
                "dropped": drop,
                "collisions": coll,
            },
        }
    return stats


def link_stats_lines(stats):
    """The statistics of a link as iproute2 prints them."""
    rx = ["bytes", "packets", "errors"]
    tx = ["bytes", "packets", "errors", "dropped", "collisions"]
    rows = [("RX", rx, stats["rx"]), ("TX", tx, stats["tx"])]
    # the minimal widths of the columns of iproute2
    widths = [10, 7, 6, 7, 7]
    for _, keys, counters in rows:
        for i, key in enumerate(keys):
            widths[i] = max(widths[i], len(str(counters[key])))
    lines = []
    for tag, keys, counters in rows:
        headers = ["collsns" if k == "collisions" else k for k in keys]
        # "RX: " uses 4 columns of the first counter
        cols = [widths[0] - 4] + widths[1:]
        lines.append(
            "    %s: " % tag
            + " ".join(h.rjust(w) for h, w in zip(headers, cols))
        )
        values = ["%*d " % (w, counters[k]) for k, w in zip(keys, widths)]
        lines.append("    " + "".join(values))
    return lines


def link_addr_show(
    argv, af, json_print, pretty_json, color, address, brief, oneline
):
    cmd = [IFCONFIG, "-v"]
    if "up" in argv:
        argv.remove("up")
        cmd.append("-u")

    # ip addr show [ dev STRING ] [ to PREFIX ]
    prefix = None
    if address and "to" in argv:
        at = argv.index("to")
        if at + 1 >= len(argv):
            return False
        try:
            prefix = ipaddress.ip_network(argv[at + 1], strict=False)
        except ValueError:
            perror(
                'Error: any valid prefix is expected rather than "%s".'
                % argv[at + 1]
            )
            exit(1)
        del argv[at : at + 2]

    if len(argv) > 0 and argv[0] == "dev":
        argv.pop(0)
    if len(argv) > 0:
        cmd.append(argv[0])
    else:
        cmd.append("-a")

    output_separator = "\\" if oneline else "\n"

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if cmd[-1] != "-a":
            perror('Device "%s" does not exist.' % cmd[-1])
            exit(1)
        perror((res.stderr + res.stdout).strip())
        return False

    links = parse_ifconfig(res.stdout, af, address)

    # Keep the addresses that are in the requested prefix
    if prefix is not None:
        for l in links:
            l["addr_info"] = [
                a
                for a in l.get("addr_info", [])
                if ipaddress.ip_address(a["local"]).version == prefix.version
                and ipaddress.ip_address(a["local"]) in prefix
            ]

    # Drop the interfaces without addresses of the family or the prefix
    if address and (af in (4, 6) or prefix is not None):
        links = [l for l in links if l.get("addr_info")]

    if SHOW_STATS:
        stats = link_stats()
        for l in links:
            if l["ifname"] in stats:
                l["stats64"] = stats[l["ifname"]]

    if json_print:
        return json_dump(links, pretty_json)

    for l in links:
        # Brief format: interface_name STATUS ip_addresses...
        if brief:
            # Interface name and state (right-padded to align)
            line = (
                colorize_ifname(color, l["ifname"], 16)
                + " "
                + colorize_op_state(color, l["operstate"], 8)
            )

            # Add addresses
            addrs = []
            for a in l.get("addr_info", []):
                addrs.append(
                    "%s/%d"
                    % (
                        colorize_inet(color, a["family"], a["local"]),
                        a["prefixlen"],
                    )
                )

            # For `ip link` output
            if not address:
                #  Add MAC address
                if "address" in l:
                    addrs.append(colorize_mac(color, l["address"]))
                # Add state flags if set
                if len(l["flags"]) > 0 and l["flags"] != [""]:
                    addrs.append("<%s>" % ",".join(l["flags"]))

            if addrs:
                line += (" " * 7) + " ".join(addrs)
            print(line)
        # Regular and oneline format
        else:
            lines = []
            # Interface header printed only for `ip link` or `ip address` without -oneline
            if not address or (address and not oneline):
                lines.append(
                    "%d: %s: %smtu %d state %s"
                    % (
                        l["ifindex"],
                        colorize_ifname(color, l["ifname"]),
                        (
                            "<" + ",".join(l["flags"]) + "> "
                            if len(l["flags"]) > 0 and l["flags"] != [""]
                            else ""
                        ),
                        l["mtu"],
                        colorize_op_state(color, l["operstate"]),
                    )
                )
                lines.append(
                    "    link/"
                    + l["link_type"]
                    + (
                        (" " + colorize_mac(color, l["address"]))
                        if "address" in l
                        else ""
                    )
                    + (
                        (" brd " + colorize_mac(color, l["broadcast"]))
                        if "broadcast" in l
                        else ""
                    )
                )
                if "stats64" in l:
                    lines += link_stats_lines(l["stats64"])
                print(output_separator.join(lines))

            for a in l.get("addr_info", []):
                print(
                    (
                        "%d: %s"
                        % (l["ifindex"], colorize_ifname(color, l["ifname"]))
                        if address and oneline
                        else ""
                    )
                    + "    %s %s"
                    % (
                        a["family"],
                        colorize_inet(color, a["family"], a["local"]),
                    )
                    + (
                        (
                            " peer %s"
                            % colorize_inet(color, a["family"], a["address"])
                        )
                        if "address" in a
                        else ""
                    )
                    + "/%d" % (a["prefixlen"])
                    + (
                        (
                            " brd "
                            + colorize_inet(color, a["family"], a["broadcast"])
                        )
                        if "broadcast" in a
                        else ""
                    )
                    + " scope %s" % a["scope"]
                )

    return True


# Help
def do_help(
    argv=None,
    af=None,
    json_print=None,
    pretty_json=None,
    color=None,
    brief=None,
    oneline=None,
):
    perror("Usage: ip [ OPTIONS ] OBJECT { COMMAND | help }")
    perror("where  OBJECT := { link | addr | route | neigh }")
    perror("       OPTIONS := { -V[ersion] | -j[son] | -p[retty] | -c[olor] |")
    perror("                    -br[ief] | -o[neline] | -4 | -6 }")
    perror(HELP_ADDENDUM)
    exit(255)


def do_help_route():
    perror("Usage: ip route list [[exact] PREFIX]")
    perror("       ip route get ADDRESS")
    perror("       ip route { add | del | replace | change } ROUTE")
    perror("       ip route flush cache")
    perror("       ip route flush table main")
    perror("ROUTE := NODE_SPEC [ INFO_SPEC ]")
    perror("NODE_SPEC := [ TYPE ] PREFIX [ table main ] [ proto static ]")
    perror("INFO_SPEC := NH [ src ADDRESS ] [ mtu [ lock ] NUMBER ]")
    perror("TYPE := { unicast | blackhole | unreachable | prohibit }")
    perror("NH := { via ADDRESS | gw ADDRESS | nexthop ADDRESS }")
    perror("      [ dev STRING ] | dev STRING")
    exit(255)


def do_help_addr():
    perror("Usage: ip addr show [ dev STRING ] [ to PREFIX ] [up]")
    perror("       ip addr { add | change | replace } PREFIX dev STRING")
    perror("               [ peer PREFIX ] [ broadcast ADDR ] [ scope SCOPE ]")
    perror("               [ valid_lft LFT ] [ preferred_lft LFT ] [ nodad ]")
    perror("       ip addr del PREFIX dev STRING")
    perror("       ip addr flush [ dev ] STRING [ scope SCOPE ] [ to PREFIX ]")
    exit(255)


def do_help_link():
    perror("Usage: ip link set dev DEVICE")
    perror("                [ { up | down } ]")
    perror("                [ address { LLADDR | factory | random } ]")
    perror("                [ mtu MTU ]")
    perror("       ip link show [ DEVICE ] [up]")
    exit(255)


def do_help_neigh():
    perror("Usage: ip neighbour { add | del | change | replace }")
    perror("                    ADDR [ lladdr LLADDR ] [ nud STATE ] dev DEV")
    perror("       ip neighbour show [ [ to ] PREFIX ] [ dev DEV ]")
    perror("       ip neighbour flush [ [ to ] PREFIX ] [ dev DEV ]")
    perror("STATE := { permanent | reachable | stale | delay | probe }")
    exit(255)


# Route Module
@help_msg(do_help_route)
def do_route(argv, af, json_print, pretty_json, color, brief, oneline):
    if not argv or (
        any_startswith(["show", "lst", "list"], argv[0]) and len(argv) <= 3
    ):
        if argv:
            argv.pop(0)
        return do_route_list(argv, af, json_print, pretty_json, color)
    elif strict_startswith("get", argv[0]) and len(argv) == 2:
        argv.pop(0)
        return do_route_get(argv, af, json_print, pretty_json, color)
    elif strict_startswith("add", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_route_add(argv, af)
    elif strict_startswith("delete", argv[0]) and len(argv) >= 2:
        argv.pop(0)
        return do_route_del(argv, af)
    elif strict_startswith("replace", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_route_replace(argv, af)
    elif strict_startswith("change", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_route_change(argv, af)
    elif strict_startswith("flush", argv[0]) and len(argv) >= 1:
        argv.pop(0)
        return do_route_flush(argv, af)
    else:
        return False
    return True


def do_route_list(argv, af, json_print, pretty_json, color):
    # argv can have SELECTOR = [[exact] PREFIX]
    argc = len(argv)
    if argc == 0:
        exact = ""
    elif argc == 1:
        exact = argv[0]
    elif argc == 2 and argv[0] == "exact":
        exact = argv[1]
    else:
        return False

    # ip route prints IPv6 or IPv4, never both
    inet = "inet6" if af == 6 else "inet"
    res = subprocess.run(
        [NETSTAT, "-nr", "-f", inet], capture_output=True, text=True
    )
    if res.returncode != 0:
        perror((res.stderr + res.stdout).strip())
        return False
    lines = res.stdout.split("\n")
    lines = lines[4:]  # Removes first 4 lines

    routes = []

    for r in lines:
        if not r.strip():
            continue
        ra = r.split()
        if len(ra) < 4:
            continue
        target = ra[0]
        gw = ra[1]
        flags = ra[2]
        # macOS Mojave and earlier vs Catalina
        dev = ra[5] if len(ra) >= 6 else ra[3]
        if flags.find("W") != -1:
            continue
        if af == 6:
            target = re.sub(r"%[^ /]+", "", target)
        else:
            target = cidr_from_netstat_dst(target)
        if flags.find("B") != -1:
            routes.append({"type": "blackhole", "dst": target, "flags": []})
            continue
        if flags.find("R") != -1:
            routes.append({"type": "unreachable", "dst": target, "flags": []})
            continue
        if re.match(r"link.+", gw):
            routes.append(
                {"dst": target, "dev": dev, "scope": "link", "flags": []}
            )
        else:
            routes.append(
                {"dst": target, "gateway": gw, "dev": dev, "flags": []}
            )

    if exact:
        routes = [route for route in routes if route.get("dst") == exact]

    if json_print:
        return json_dump(routes, pretty_json)

    for route in routes:
        if "type" in route:
            print(
                "%s %s"
                % (route["type"], colorize_inet(color, inet, route["dst"]))
            )
        elif "scope" in route:
            print(
                "%s dev %s scope %s"
                % (
                    colorize_inet(color, inet, route["dst"]),
                    colorize_ifname(color, route["dev"]),
                    route["scope"],
                )
            )
        elif "gateway" in route:
            print(
                "%s via %s dev %s"
                % (
                    colorize_inet(color, inet, route["dst"]),
                    colorize_inet(color, inet, route["gateway"]),
                    colorize_ifname(color, route["dev"]),
                )
            )

    return True


ROUTE_TYPES = {"unicast": None, "blackhole": "-blackhole"}
ROUTE_TYPES.update({"unreachable": "-reject", "prohibit": "-reject"})


def parse_route(argv, af):
    """
    Parse ROUTE := [ TYPE ] PREFIX [ INFO_SPEC ] of "ip route add | del |
    replace | change", return the route as a dict, or None.
    """
    argv = list(argv)
    route = {"type": "unicast"}
    if argv and argv[0] in ("throw", "local", "broadcast", "anycast", "nat"):
        not_implemented(argv[0], "macOS has no such route type")
    if argv and argv[0] in ROUTE_TYPES:
        route["type"] = argv.pop(0)
    if not argv:
        return None
    route["prefix"] = argv.pop(0)
    while argv:
        arg = argv.pop(0)
        if arg in ["via", "nexthop", "gw"] and argv:
            gateway = argv.pop(0)
            if arg == "nexthop" and gateway == "via":
                if not argv:
                    return None
                gateway = argv.pop(0)
            route["via"] = gateway
        elif arg in ["dev", "oif"] and argv:
            route["dev"] = argv.pop(0)
        elif arg == "src" and argv:
            route["src"] = argv.pop(0)
        elif arg == "mtu" and argv:
            if argv[0] == "lock":
                argv.pop(0)
                route["mtu_lock"] = True
            if not argv or not argv[0].isdigit():
                return None
            route["mtu"] = argv.pop(0)
        elif arg == "scope" and argv:
            # a route via a device only is scope link already
            argv.pop(0)
        elif arg in ["table", "proto", "protocol"] and argv:
            value = argv.pop(0)
            if arg == "table" and value not in ["main", "254"]:
                not_implemented("table", "macOS has one routing table")
            if arg != "table" and value not in ["static", "boot"]:
                not_implemented(arg, "macOS routes have no protocol")
        elif arg in ["metric", "preference", "priority"] and argv:
            not_implemented(arg, "macOS routes have no metric")
        elif arg == "onlink":
            not_implemented(arg, "macOS checks the gateway")
        else:
            return None
    route["inet6"] = (
        af == 6 or ":" in route["prefix"] or ":" in route.get("via", "")
    )
    return route


def route_gateway(route):
    """Gateway of a route for route(8), a link-local one scoped to dev."""
    gateway = route["via"]
    if route.get("dev") and gateway.lower().startswith("fe80:"):
        gateway += "%" + route["dev"]
    return gateway


def route_add_cmd(route, verb="add"):
    cmd = [SUDO, ROUTE, "-n", verb]
    if route["inet6"]:
        cmd.append("-inet6")
    cmd.append(route["prefix"])
    flag = ROUTE_TYPES[route["type"]]
    if flag:
        # macOS discard and reject routes go to the loopback
        cmd += ["::1" if route["inet6"] else "127.0.0.1", flag]
    elif "via" in route:
        cmd.append(route_gateway(route))
        if route.get("dev"):
            cmd += ["-ifp", route["dev"]]
    elif route.get("dev"):
        cmd += ["-interface", route["dev"]]
    else:
        perror("Error: either via or dev is expected.")
        exit(255)
    if route.get("src"):
        cmd += ["-ifa", route["src"]]
    if route.get("mtu"):
        if route.get("mtu_lock"):
            cmd.append("-lock")
        cmd += ["-mtu", route["mtu"]]
    return cmd


def route_del_cmd(route):
    cmd = [SUDO, ROUTE, "-n", "delete"]
    if route["inet6"]:
        cmd.append("-inet6")
    cmd.append(route["prefix"])
    if route["type"] == "unicast" and "via" in route:
        cmd.append(route_gateway(route))
    return cmd


def do_route_add(argv, af):
    route = parse_route(argv, af)
    if route is None:
        return False
    return execute_cmd(route_add_cmd(route))


def do_route_del(argv, af):
    route = parse_route(argv, af)
    if route is None:
        return False
    return execute_cmd(route_del_cmd(route))


def do_route_replace(argv, af):
    # create the route if it does not exist, like iproute2
    route = parse_route(argv, af)
    if route is None:
        return False
    execute_cmd(route_del_cmd(route), check=False)
    return execute_cmd(route_add_cmd(route))


def do_route_change(argv, af):
    route = parse_route(argv, af)
    if route is None:
        return False
    if route["type"] != "unicast":
        execute_cmd(route_del_cmd(route))
        return execute_cmd(route_add_cmd(route))
    return execute_cmd(route_add_cmd(route, "change"))


def do_route_flush(argv, af):
    if not argv:
        perror('"ip route flush" requires arguments.')
        perror("")
        return False

    # https://github.com/brona/iproute2mac/issues/38
    # http://linux-ip.net/html/tools-ip-route.html
    if argv[0] == "cache":
        print("iproute2mac: There is no route cache to flush in MacOS,")
        print("             returning 0 status code for compatibility.")
        return True
    elif len(argv) == 2 and argv[0] == "table" and argv[1] == "main":
        family = "-inet6" if af == 6 else "-inet"
        print("iproute2mac: Flushing all routes")
        return execute_cmd([SUDO, ROUTE, "-n", "flush", family])
    else:
        return False


def do_route_get(argv, af, json_print, pretty_json, color):
    target = argv[0]

    cmd = [ROUTE, "-n", "get"]
    if ":" in target or af == 6:
        cmd.append("-inet6")
        family = socket.AF_INET6
        color_af = "inet6"
    else:
        family = socket.AF_INET
        color_af = "inet"

    cmd.append(target)

    res = subprocess.run(cmd, capture_output=True, text=True)
    res_text = (
        (res.stderr + res.stdout).strip()
        if res.returncode != 0
        else res.stdout
    )
    if res.returncode != 0:
        perror(res_text)
        return False
    if res_text.find("not in table") >= 0:
        perror(res_text)
        exit(1)

    res = dict(
        re.findall(
            r"^\W*((?:route to|destination|gateway|interface)): (.+)$",
            res_text,
            re.MULTILINE,
        )
    )

    if "route to" not in res or "interface" not in res:
        perror(res_text.strip())
        return False

    route = {"dst": res["route to"], "dev": res["interface"]}

    if "gateway" in res:
        route["gateway"] = res["gateway"]

    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect((route["dst"], 7))
            route["prefsrc"] = s.getsockname()[0]
    except Exception:
        pass

    route["flags"] = []
    route["uid"] = os.getuid()
    route["cache"] = []

    if json_print:
        return json_dump([route], pretty_json)

    print(
        colorize_inet(color, color_af, route["dst"])
        + (
            (" via " + colorize_inet(color, color_af, route["gateway"]))
            if "gateway" in route
            else ""
        )
        + " dev "
        + colorize_ifname(color, route["dev"])
        + (
            (" src " + colorize_inet(color, color_af, route["prefsrc"]))
            if "prefsrc" in route
            else ""
        )
        + " uid "
        + str(route["uid"])
    )

    return True


# Addr Module
@help_msg(do_help_addr)
def do_addr(argv, af, json_print, pretty_json, color, brief, oneline):
    if not argv:
        argv.append("show")

    if any_startswith(["show", "lst", "list"], argv[0]):
        argv.pop(0)
        return do_addr_show(
            argv, af, json_print, pretty_json, color, brief, oneline
        )
    elif strict_startswith("add", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_addr_add(argv, af)
    elif strict_startswith("change", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_addr_add(argv, af, "change")
    elif strict_startswith("replace", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_addr_add(argv, af, "replace")
    elif strict_startswith("delete", argv[0]) and len(argv) >= 3:
        argv.pop(0)
        return do_addr_del(argv, af)
    elif strict_startswith("flush", argv[0]):
        argv.pop(0)
        return do_addr_flush(argv, af)
    else:
        return False
    return True


# Scopes of "ip addr flush ... scope SCOPE", numeric values of iproute2
ADDR_SCOPES = {
    "global": 0,
    "site": 200,
    "link": 253,
    "host": 254,
    "nowhere": 255,
}


def do_addr_flush(argv, af):
    # ip addr flush [ dev ] IFNAME [ scope SCOPE ] [ to PREFIX ]
    dev = None
    scope = None
    prefix = None
    try:
        while argv:
            arg = argv.pop(0)
            if arg == "dev":
                dev = argv.pop(0)
            elif arg == "scope":
                scope = argv.pop(0)
                if scope.isdigit():
                    names = {v: k for k, v in ADDR_SCOPES.items()}
                    scope = names[int(scope)]
                elif scope not in ADDR_SCOPES:
                    return False
            elif arg == "to":
                prefix = ipaddress.ip_network(argv.pop(0), strict=False)
            elif dev is None:
                dev = arg
            else:
                return False
    except (IndexError, KeyError, ValueError):
        return False
    if dev is None and scope is None and prefix is None:
        perror("Flush requires arguments.")
        exit(1)

    cmd = [IFCONFIG, "-v", dev if dev else "-a"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        perror('Device "%s" does not exist.' % dev)
        exit(1)

    for link in parse_ifconfig(res.stdout, af, True):
        for a in link.get("addr_info", []):
            if scope is not None and a["scope"] != scope:
                continue
            local = ipaddress.ip_address(a["local"])
            if prefix is not None and (
                local.version != prefix.version or local not in prefix
            ):
                continue
            inet = "inet6" if local.version == 6 else "inet"
            execute_cmd(
                [SUDO, IFCONFIG, link["ifname"], inet, a["local"], "delete"]
            )
    return True


def do_addr_show(argv, af, json_print, pretty_json, color, brief, oneline):
    return link_addr_show(
        argv, af, json_print, pretty_json, color, True, brief, oneline
    )


# Flags of "ip addr add" that macOS addresses do not have
ADDR_FLAGS = ["noprefixroute", "home", "mngtmpaddr", "optimistic", "autojoin"]


def addr_exists(dev, ip):
    """Whether dev has the address ip, dev must exist."""
    res = subprocess.run([IFCONFIG, "-v", dev], capture_output=True, text=True)
    if res.returncode != 0:
        perror('Cannot find device "%s"' % dev)
        exit(1)
    for link in parse_ifconfig(res.stdout, -1, True):
        for a in link.get("addr_info", []):
            if ipaddress.ip_address(a["local"].split("%")[0]) == ip:
                return True
    return False


def execute_cmd_nodad(cmd):
    """Run cmd adding an IPv6 address without duplicate address detection:
    macOS has no such flag, but a global count of DAD probes."""
    res = subprocess.run(
        [SYSCTL, "-n", "net.inet6.ip6.dad_count"],
        capture_output=True,
        text=True,
    )
    count = res.stdout.strip()
    if res.returncode != 0 or count == "0":
        return execute_cmd(cmd)
    execute_cmd([SUDO, SYSCTL, "-w", "net.inet6.ip6.dad_count=0"])
    try:
        return execute_cmd(cmd)
    finally:
        execute_cmd([SUDO, SYSCTL, "-w", "net.inet6.ip6.dad_count=" + count])


def do_addr_add(argv, af, verb="add"):
    # ip addr { add | change | replace } IFADDR dev IFNAME [ LIFETIME ]
    #         [ CONFFLAG-LIST ]
    local = peer = dev = brd = scope = None
    nodad = False
    lifetimes = {}
    while argv:
        arg = argv.pop(0)
        if arg == "dev" and argv:
            dev = argv.pop(0)
        elif arg in ["peer", "remote"] and argv:
            peer = argv.pop(0)
        elif arg in ["broadcast", "brd"] and argv:
            brd = argv.pop(0)
        elif arg == "scope" and argv:
            scope = argv.pop(0)
        elif arg in ["valid_lft", "preferred_lft"] and argv:
            lifetimes[arg] = argv.pop(0)
        elif arg == "nodad":
            nodad = True
        elif arg in ADDR_FLAGS:
            not_implemented(arg, "macOS addresses have no such flag")
        elif arg in ["label", "metric", "proto", "protocol", "anycast"]:
            not_implemented(arg, "macOS addresses have no " + arg)
        elif local is None:
            if arg == "local" and argv:
                arg = argv.pop(0)
            local = arg
        else:
            return False
    if local is None:
        return False
    if dev is None:
        perror('Not enough information: "dev" argument is required.')
        exit(1)
    try:
        # like iproute2, an address without a prefix length is a host
        ifaddr = ipaddress.ip_interface(local)
    except ValueError:
        perror('Error: inet prefix is expected rather than "%s".' % local)
        exit(1)
    if af in (4, 6) and af != ifaddr.version:
        return False
    if scope is not None:
        expected = addr_scope(str(ifaddr.ip))
        if scope not in [expected, str(ADDR_SCOPES[expected])]:
            not_implemented(
                "scope " + scope, "macOS sets the scope from the address"
            )

    exists = addr_exists(dev, ifaddr.ip)
    # like Linux, "change" adds a missing address, as "replace" does
    if verb == "add" and exists:
        perror("RTNETLINK answers: File exists")
        exit(2)

    cmd = [SUDO, IFCONFIG, dev]
    if ifaddr.version == 6:
        cmd.append("inet6")
    cmd.extend(["add", str(ifaddr)])
    if peer:
        cmd.append(peer)
    if brd not in [None, "+"]:
        if ifaddr.version == 6:
            return False
        cmd.extend(["broadcast", brd])
    for name, value in lifetimes.items():
        if value == "forever":
            continue
        if ifaddr.version == 4:
            not_implemented(name, "macOS IPv4 addresses do not expire")
        if not value.isdigit():
            return False
        cmd.extend(["vltime" if name == "valid_lft" else "pltime", value])
    if ifaddr.version == 6 and (nodad or exists):
        # macOS checks again an address that it adds a second time
        return execute_cmd_nodad(cmd)
    return execute_cmd(cmd)


def do_addr_del(argv, af):
    if len(argv) < 2:
        return False
    if argv[1] != "dev":
        return False
    argv.pop(1)
    try:
        addr = argv[0]
        dev = argv[1]
    except IndexError:
        perror("dev not found")
        exit(1)
    if len(argv) > 2:
        return False
    inet = "inet"
    if ":" in addr or af == 6:
        af = 6
        inet = "inet6"
    return execute_cmd([SUDO, IFCONFIG, dev, inet, addr, "remove"])


# Link module
@help_msg(do_help_link)
def do_link(argv, af, json_print, pretty_json, color, brief, oneline):
    if not argv:
        argv.append("show")

    if strict_startswith("set", argv[0]):
        argv.pop(0)
        return do_link_set(argv, af)
    elif any_startswith(["show", "lst", "list"], argv[0]):
        argv.pop(0)
        return do_link_show(
            argv, af, json_print, pretty_json, color, brief, oneline
        )
    else:
        return False
    return True


def do_link_show(argv, af, json_print, pretty_json, color, brief, oneline):
    return link_addr_show(
        argv, af, json_print, pretty_json, color, False, brief, oneline
    )


def do_link_set(argv, af):
    if (
        not argv
        or not argv[0]
        or (argv[0] == "dev" and (len(argv) < 2 or not argv[1]))
    ):
        perror('Not enough information: "dev" argument is required.')
        return False

    if argv[0] == "dev":
        argv.pop(0)

    dev = argv.pop(0)

    ifconfig_dev_cmd = [SUDO, IFCONFIG, dev]
    try:
        args = iter(argv)
        for arg in args:
            if arg == "up":
                if not execute_cmd(ifconfig_dev_cmd + ["up"]):
                    return False
            elif arg == "down":
                if not execute_cmd(ifconfig_dev_cmd + ["down"]):
                    return False
            elif arg in ["address", "addr", "lladdr"]:
                addr = next(args)
                if addr in ["random", "rand"]:
                    addr = randomMAC()
                elif addr == "factory":
                    res = subprocess.run(
                        [NETWORKSETUP, "-listallhardwareports"],
                        capture_output=True,
                        text=True,
                    )
                    if res.returncode != 0:
                        return False
                    addr = None
                    for stanza in res.stdout.split("\n\n"):
                        dev_match = re.search(
                            r"^Device: (.+)$", stanza, re.MULTILINE
                        )
                        mac_match = re.search(
                            r"^Ethernet Address: (.+)$", stanza, re.MULTILINE
                        )
                        if (
                            dev_match
                            and dev_match.group(1) == dev
                            and mac_match
                        ):
                            addr = mac_match.group(1)
                            break
                    if not addr or addr == "N/A":
                        perror(
                            "Factory MAC address not found for {}".format(dev)
                        )
                        return False
                if not execute_cmd(ifconfig_dev_cmd + ["lladdr", addr]):
                    return False
            elif arg == "mtu":
                mtu = int(next(args))
                if not execute_cmd(ifconfig_dev_cmd + ["mtu", str(mtu)]):
                    return False
            else:
                perror('Option "{}" is unknown, try "ip link help".'.format(arg))
                return False
    except StopIteration:
        perror("Missing argument value.")
        return False
    except ValueError as e:
        perror("Invalid argument: {}".format(e))
        return False
    return True


# Neigh module
@help_msg(do_help_neigh)
def do_neigh(argv, af, json_print, pretty_json, color, brief, oneline):
    if not argv:
        argv.append("show")

    if any_startswith(["show", "list", "lst"], argv[0]) and len(argv) <= 5:
        argv.pop(0)
        return do_neigh_show(argv, af, json_print, pretty_json, color)
    elif strict_startswith("flush", argv[0]):
        argv.pop(0)
        return do_neigh_flush(argv, af)
    elif strict_startswith("add", argv[0]):
        argv.pop(0)
        return do_neigh_modify("add", argv, af)
    elif strict_startswith("delete", argv[0]):
        argv.pop(0)
        return do_neigh_modify("del", argv, af)
    elif strict_startswith("change", argv[0]) or argv[0] == "chg":
        argv.pop(0)
        return do_neigh_modify("change", argv, af)
    elif strict_startswith("replace", argv[0]):
        argv.pop(0)
        return do_neigh_modify("replace", argv, af)
    else:
        return False


def mac_linux(mac):
    """A MAC address as iproute2 prints it: 2:0:0:0:2:a -> 02:00:00:00:02:0a"""
    try:
        return ":".join("%02x" % int(x, 16) for x in mac.split(":"))
    except ValueError:
        return mac


def neigh_list(af, dev=None, prefix=None):
    """
    Neighbours on dev with their address in prefix, or None when ndp(8) or
    arp(8) fails. "_name" is the address that arp(8) or ndp(8) takes.
    """
    nd_ll_states = {
        "R": "REACHABLE",
        "S": "STALE",
        "D": "DELAY",
        "P": "PROBE",
        "I": "INCOMPLETE",
        "N": "INCOMPLETE",
        "W": "INCOMPLETE",
    }

    neighs = []

    if af != 4:
        res = subprocess.run([NDP, "-an"], capture_output=True, text=True)
        if res.returncode != 0:
            perror((res.stderr + res.stdout).strip())
            return None
        for row in res.stdout.splitlines()[1:]:
            cols = row.split()
            if len(cols) < 5:
                continue
            entry = {"dst": re.sub(r"%.+$", "", cols[0])}
            if cols[1] != "(incomplete)":
                entry["lladdr"] = mac_linux(cols[1])
            entry["dev"] = cols[2]
            if dev and entry["dev"] != dev:
                continue
            if prefix and ipaddress.ip_address(entry["dst"]) not in prefix:
                continue
            if cols[1] == "(incomplete)" and cols[4] != "R":
                entry["state"] = ["INCOMPLETE"]
            elif cols[3] == "permanent":
                entry["state"] = ["PERMANENT"]
            else:
                entry["state"] = [nd_ll_states.get(cols[4], "UNKNOWN")]
            if len(cols) >= 6 and cols[5] == "R":
                # iproute2 outputs null in its json
                entry["router"] = None
            entry["_name"] = cols[0]
            neighs.append(entry)

    if af != 6:
        args = [ARP, "-an"]
        if dev:
            args += ["-i", dev]

        res = subprocess.run(args, capture_output=True, text=True)
        if res.returncode != 0:
            perror((res.stderr + res.stdout).strip())
            return None
        for row in res.stdout.splitlines():
            # ? (192.0.2.2) at 2:0:0:0:2:2 on en0 ifscope permanent [ethernet]
            m = re.match(r"^\S+ \(([\d.]+)\) at (\S+) on (\S+)(.*)$", row)
            if not m:
                continue
            entry = {"dst": m.group(1)}
            if m.group(2) != "(incomplete)":
                entry["lladdr"] = mac_linux(m.group(2))
            entry["dev"] = m.group(3)
            if dev and entry["dev"] != dev:
                continue
            if prefix and ipaddress.ip_address(entry["dst"]) not in prefix:
                continue
            if m.group(2) == "(incomplete)":
                entry["state"] = ["INCOMPLETE"]
            elif "permanent" in m.group(4).split():
                entry["state"] = ["PERMANENT"]
            else:
                entry["state"] = ["REACHABLE"]
            # router field is ipv6 feature, iproute2 doesn't include router element if not set
            # entry["router"] = False
            entry["_name"] = entry["dst"]
            neighs.append(entry)

    return neighs


def neigh_dev(name):
    """The device of a neighbour, which must exist."""
    ifnames = subprocess.run(
        [IFCONFIG, "-l"], capture_output=True, text=True
    ).stdout.split()
    if name not in ifnames:
        perror('Cannot find device "%s"' % name)
        exit(1)
    return name


def parse_neigh_selector(argv):
    """[ [ to ] PREFIX ] [ dev DEV ] of "ip neigh show" and "flush"."""
    prefix = None
    dev = None
    try:
        while argv:
            arg = argv.pop(0)
            if arg == "to":
                prefix = argv.pop(0)
            elif arg == "dev":
                dev = argv.pop(0)
            elif arg == "nud":
                not_implemented(
                    arg, "neighbours are selected by address and dev"
                )
            elif prefix is None:
                prefix = arg
            else:
                return None
        if prefix:
            prefix = ipaddress.ip_network(prefix, strict=False)
    except (IndexError, ValueError):
        return None
    if dev:
        dev = neigh_dev(dev)
    return (prefix, dev)


def do_neigh_show(argv, af, json_print, pretty_json, color):
    selector = parse_neigh_selector(argv)
    if selector is None:
        return False
    prefix, dev = selector

    neighs = neigh_list(af, dev, prefix)
    if neighs is None:
        return False
    for nb in neighs:
        nb.pop("_name")

    if json_print:
        return json_dump(neighs, pretty_json)

    for nb in neighs:
        print(
            colorize_inet(
                color, "inet6" if ":" in nb["dst"] else "inet", nb["dst"]
            )
            + (
                ""
                if nb["dev"] is None
                else " dev " + colorize_ifname(color, nb["dev"])
            )
            + (
                ""
                if "lladdr" not in nb
                else " lladdr " + colorize_mac(color, nb["lladdr"])
            )
            + (" router" if "router" in nb else "")
            + " %s" % (nb["state"][0])
        )

    return True


def neigh_delete(nb):
    if ":" in nb["dst"]:
        # ndp(8) deletes the first of the entries of the address
        return execute_cmd([SUDO, NDP, "-d", nb["_name"]])
    return execute_cmd([SUDO, ARP, "-d", nb["_name"], "ifscope", nb["dev"]])


def do_neigh_flush(argv, af):
    if not argv:
        perror("Flush requires arguments.")
        exit(1)
    selector = parse_neigh_selector(argv)
    if selector is None:
        return False
    prefix, dev = selector

    neighs = neigh_list(af, dev, prefix)
    if neighs is None:
        return False
    # like iproute2, keep the permanent entries, the addresses of macOS too
    ok = True
    for nb in neighs:
        if nb["state"] != ["PERMANENT"]:
            ok = neigh_delete(nb) and ok
    return ok


NUD_STATES = {
    "permanent": [],
    "reachable": ["temp"],
    "stale": ["temp"],
    "delay": ["temp"],
    "probe": ["temp"],
}


def do_neigh_modify(cmd, argv, af):
    # ip neigh { add | del | change | replace } [ to ] ADDR
    #          [ lladdr LLADDR ] [ nud STATE ] dev DEV
    dst = lladdr = dev = None
    nud = "permanent"
    while argv:
        arg = argv.pop(0)
        if arg == "lladdr" and argv:
            lladdr = argv.pop(0)
        elif arg == "nud" and argv:
            nud = argv.pop(0)
        elif arg == "dev" and argv:
            dev = argv.pop(0)
        elif arg in ["proxy", "router", "extern_learn", "managed", "use"]:
            not_implemented(arg, "macOS neighbours have no such flag")
        elif arg in ["protocol", "proto"]:
            not_implemented(arg, "macOS neighbours have no protocol")
        elif dst is None:
            if arg == "to" and argv:
                arg = argv.pop(0)
            dst = arg
        else:
            return False
    if dst is None or dev is None:
        perror("Device and destination are required arguments.")
        exit(255)
    try:
        addr = ipaddress.ip_address(dst)
    except ValueError:
        perror('Error: any valid address is expected rather than "%s".' % dst)
        exit(1)
    if af in (4, 6) and af != addr.version:
        return False
    if nud not in NUD_STATES:
        not_implemented("nud " + nud, "macOS has static and expiring entries")
    if cmd != "del" and lladdr is None:
        not_implemented(
            "ip neigh %s without lladdr" % cmd,
            "a neighbour of macOS needs its link layer address",
        )
    dev = neigh_dev(dev)
    prefix = ipaddress.ip_network(addr)

    existing = neigh_list(addr.version, dev, prefix)
    if existing is None:
        return False
    if cmd == "add" and existing:
        perror("RTNETLINK answers: File exists")
        exit(2)
    if cmd in ["del", "change"] and not existing:
        perror("RTNETLINK answers: No such file or directory")
        exit(2)

    if addr.version == 4:
        if cmd == "del":
            return execute_cmd([SUDO, ARP, "-d", dst, "ifscope", dev])
        # arp(8) replaces an existing entry
        return execute_cmd(
            [SUDO, ARP, "-s", dst, lladdr] + NUD_STATES[nud] + ["ifscope", dev]
        )

    for nb in existing:
        neigh_delete(nb)
    if cmd == "del":
        return True
    name = dst
    if addr.is_link_local:
        name += "%" + dev
    else:
        # ndp(8) adds the entry to the interface of the route to dst
        res = subprocess.run(
            [ROUTE, "-n", "get", "-inet6", dst], capture_output=True, text=True
        )
        m = re.search(r"interface: (\S+)", res.stdout)
        if not m or m.group(1) != dev:
            not_implemented(
                "dev", "macOS puts a neighbour on the interface of its route"
            )
    execute_cmd([SUDO, NDP, "-s", name, lladdr] + NUD_STATES[nud])
    # the lookup of ndp(8) leaves an empty entry of dst, which comes first
    # and hides the new one: delete it
    added = neigh_list(6, dev, prefix) or []
    if [nb for nb in added if "lladdr" not in nb]:
        execute_cmd([SUDO, NDP, "-d", name])
        added = neigh_list(6, dev, prefix) or []
    if not [nb for nb in added if nb.get("lladdr") == mac_linux(lladdr)]:
        perror("iproute2mac: ndp(8) did not add the neighbour.")
        exit(2)
    return True


# Match iproute2 commands
# https://git.kernel.org/pub/scm/network/iproute2/iproute2.git/tree/ip/ip.c#n86
cmds = [
    ("address", do_addr),
    ("route", do_route),
    ("neighbor", do_neigh),
    ("neighbour", do_neigh),
    ("link", do_link),
    ("help", do_help),
]


@help_msg(do_help)
def main(argv):
    global SHOW_STATS
    opts = parse_cli_options(
        argv,
        "ip",
        do_help,
        allow_af=True,
        allow_brief=True,
        allow_batch=True,
        allow_stats=True,
    )
    if opts is None or not argv:
        return False
    SHOW_STATS = opts["stats"]

    color_scheme = get_color_scheme(opts["color_mode"], opts["json_print"])

    for cmd, cmd_func in cmds:
        if strict_startswith(cmd, argv[0]):
            argv.pop(0)
            # Functions return true or terminate with exit(255)
            # See help_msg and do_help*
            return cmd_func(
                argv,
                opts["af"],
                opts["json_print"],
                opts["pretty_json"],
                color_scheme,
                opts["brief"],
                opts["oneline"],
            )

    perror('Object "{}" is unknown, try "ip help".'.format(argv[0]))
    exit(1)


if __name__ == "__main__":
    # Match iproute2: exit silently on SIGPIPE (e.g. `ip route | head`)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    sys.exit(0 if main(sys.argv[1:]) else 1)
