#!/usr/bin/env python3
"""Unit tests for iproute2mac using recorded macOS command output fixtures."""

import io
import os
import socket as std_socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# the state that "ip link add" saves goes to a directory of the tests
STATE_DIR = tempfile.TemporaryDirectory(prefix="iproute2mac-test-")
os.environ["IPROUTE2MAC_RUNDIR"] = STATE_DIR.name

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

import bridge  # noqa: E402
import ip  # noqa: E402
import iproute2mac  # noqa: E402
import ss  # noqa: E402
import tc  # noqa: E402

IFCONFIG_FIXTURE = """\
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384 index 1
\toptions=1203<RXCSUM,TXCSUM,TXSTATUS,SW_TIMESTAMP>
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
\tinet6 fe80::1%lo0 prefixlen 64 scopeid 0x1
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500 index 6
\tether 00:11:22:33:44:55
\tinet 192.168.1.10 netmask 0xffffff00 broadcast 192.168.1.255
\tinet6 fe80::1234:5678:9abc:def0%en0 prefixlen 64 secured scopeid 0x6
\tstatus: active
utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380 index 12
\tinet 10.8.0.2 --> 10.8.0.1 netmask 0xffffffff
bridge0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500 index 15
\tether 02:00:00:00:00:01
\tmaxage 20 holdcnt 6 proto rstp maxaddr 100 timeout 1200
\tmember: en0 flags=3<LEARNING,DISCOVER>
\t\tifmaxaddr 0 port 6 priority 128 path cost 20000
\tstatus: active
"""

NETSTAT_NA_FIXTURE = """\
Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)
tcp4       0      0  127.0.0.1.8080         *.*                    LISTEN
tcp4       0      0  192.168.1.10.54321     93.184.216.34.443      ESTABLISHED
udp4       0      0  *.5353                 *.*
udp6       0      0  *.*                    *.*
Active LOCAL (UNIX) domain sockets
Address          Type   Recv-Q Send-Q            Inode             Conn             Refs          Nextref Addr
9988ddb9edff6c80 stream      0      0                0                0                0                0 /var/run/mDNSResponder
12f94f4cef6131da stream      0      0                0 9988ddb9edff6c80                0                0
"""

# netstat cuts IPv6 addresses after 16 characters, unless "-l" is given
NETSTAT_NA_INET6_FIXTURE = """\
Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address                                 Foreign Address                               (state)
tcp6       0      0  2001:db8:1234:56.40001 2001:db8:1234:56.49163 ESTABLISHED
tcp6       0      0  2001:db8:1234:56.40001 *.*                    LISTEN
udp6       0      0  2001:db8:1234:56.40003 *.*
"""

NETSTAT_NAL_INET6_FIXTURE = """\
Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)
tcp6       0      0  2001:db8:1234:5678:9abc:def0:1234:5678.40001  2001:db8:1234:5678:9abc:def0:1234:9999.49163  ESTABLISHED
tcp6       0      0  2001:db8:1234:5678:9abc:def0:1234:5678.40001  *.*                                           LISTEN
udp6       0      0  2001:db8:1234:5678:9abc:def0:1234:5678.40003  *.*
"""

# "netstat -nal" ends with the tables of the kernel
NETSTAT_NAL_KERNEL_FIXTURE = """\
Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address                                 Foreign Address                               (state)
tcp4       0      0  192.0.2.12.49166                              198.51.100.27.443                             ESTABLISHED
udp46      0      0  *.57489                                       *.*
icm4       0      0  *.*                                           *.*
Active Multipath Internet connections
Proto/ID  Flags      Local Address          Foreign Address        (state)
mptcp/00  00000006/00000002                                        ESTABLISHED
      [tok(0) snd(0xb45e85f5ba761c12) rcv(0) aid(2)]
 tcp4/01  00042108   192.0.2.12.49166                              198.51.100.27.443                             ESTABLISHED
      [relseq(0001), err(0)]
icm6       0      0  *.*                                           *.*
Active LOCAL (UNIX) domain sockets
Address          Type   Recv-Q Send-Q            Inode             Conn             Refs          Nextref Addr
bb7d21b9d4f48f35 stream      0      0 9fcdb0dfcd610a75                0                0                0 /tmp/st.sock
Registered kernel control modules
id       flags    pcbcount rcvbuf   sndbuf   name
       4        9        0   524288   524288 com.apple.content-filter
       6       21        0    65536    65536 com.apple.net.ipsec_control
       a        1        0    65536    65536 com.apple.net.rvi_control
Active kernel event sockets
Proto Recv-Q Send-Q vendor  class  subcl
kevt       0      0      1      1      9
Active kernel control sockets
Proto Recv-Q Send-Q   unit     id name
kctl       0      0      1      2 com.apple.flow-divert
Active routing sockets
Proto  Recv-Q Send-Q Local Address                            Foreign Address
unspec   4824      0
Active VSock sockets
Proto  Type   Recv-Q Send-Q Local Address      Foreign Address    State
vsock  stream      0      0 3:1026             2:496893958        ESTABLISHED
"""

IFCONFIG_NO_CARRIER_FIXTURE = """\
en1: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500 index 7
\tether 00:11:22:33:44:66
\tstatus: inactive
en2: flags=8822<BROADCAST,SMART,SIMPLEX,MULTICAST> mtu 1500 index 8
\tether 00:11:22:33:44:77
\tstatus: inactive
"""

NETSTAT_IBDN_FIXTURE = """\
Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll Drop
lo0        16384 <Link#1>                         12345     0    2345678    12346     0    2345679     0   0
lo0        16384 127           127.0.0.1          12345     -    2345678    12346     -    2345679     -   -
en0        1500  <Link#6>      00:11:22:33:44:55   1000     2     500000      900     1     400000     0   3
en1*       1500  <Link#7>      00:11:22:33:44:66      0     0          0        0     0          0     0   0
"""

IFCONFIG_FETH_FIXTURE = """\
feth0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500 index 20
\tether 02:aa:bb:cc:dd:01
\tstatus: active
feth1: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500 index 21
\tether 02:aa:bb:cc:dd:02
\tstatus: active
"""

NETSTAT_FETH_FIXTURE = """\
Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll Drop
feth0      1500  <Link#20>     02:aa:bb:cc:dd:01     10     0       1000       20     0       2000     0   0
"""

IFCONFIG_LO_FIXTURE = """\
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384 index 1
\tinet 127.0.0.1 netmask 0xff000000
\tinet 192.0.2.201 netmask 0xffffffff
\tinet 192.0.2.202 netmask 0xffffffff
\tinet6 ::1 prefixlen 128
\tinet6 fe80::1%lo0 prefixlen 64 scopeid 0x1
\tinet6 2001:db8:ffff::1 prefixlen 128
"""

NDP_AN_FIXTURE = """\
Neighbor                        Linklayer Address  Netif Expire    St Flgs Prbs
fe80::1%lo0                     (incomplete)         lo0 permanent R
2001:db8:231::1                 2:0:0:0:2:31      feth0 permanent R
fe80::2%feth0                   2:0:0:0:2:36      feth0 23h59m58s S R
"""

ARP_AN_FIXTURE = """\
? (192.0.2.232) at 2:0:0:0:2:32 on feth0 ifscope permanent [ethernet]
? (192.0.2.233) at 2:0:0:0:2:37 on feth0 ifscope [ethernet]
? (192.0.2.240) at (incomplete) on feth0 ifscope [ethernet]
"""

NETWORKSETUP_FIXTURE = """\
Hardware Port: Thunderbolt Bridge
Device: bridge0

Hardware Port: Wi-Fi
Device: en0
Ethernet Address: aa:bb:cc:dd:ee:ff
"""


class TestIproute2macHelpers(unittest.TestCase):
    def test_colorize_mac_respects_ljust(self):
        res = iproute2mac.colorize_mac("none", "00:11:22:33:44:55", ljust=20)
        self.assertEqual(res, "00:11:22:33:44:55   ")

    def test_help_msg_rejects_non_function(self):
        with self.assertRaises(TypeError):
            iproute2mac.help_msg(None)

    def test_check_enable_color_handles_missing_tput(self):
        with (
            patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True),
            patch("sys.stdout.isatty", return_value=True),
            patch(
                "iproute2mac.subprocess.check_output",
                side_effect=FileNotFoundError("tput"),
            ),
        ):
            self.assertTrue(iproute2mac._check_enable_color("auto", False))

    def test_parse_ifconfig_links(self):
        links = iproute2mac.parse_ifconfig_links(
            IFCONFIG_FIXTURE,
            af=-1,
            address=True,
            parse_bridge=True,
            sort_by_ifindex=True,
        )
        self.assertEqual(
            [l["ifname"] for l in links], ["lo0", "en0", "utun0", "bridge0"]
        )
        utun = links[2]
        self.assertEqual(utun["addr_info"][0]["address"], "10.8.0.1")
        br = links[3]
        self.assertEqual(br["bridge"]["members"][0]["ifname"], "en0")
        self.assertEqual(br["bridge"]["members"][0]["cost"], 20000)

    def test_addr_scope_like_iproute2(self):
        for local, scope in [
            ("127.0.0.1", "host"),
            ("::1", "host"),
            ("fe80::1", "link"),
            ("169.254.1.2", "link"),
            ("192.168.1.10", "global"),
            ("2001:db8::1", "global"),
        ]:
            self.assertEqual(iproute2mac.addr_scope(local), scope, local)

    def test_parse_ifconfig_links_sets_the_scope(self):
        links = {
            l["ifname"]: l
            for l in iproute2mac.parse_ifconfig_links(
                IFCONFIG_FIXTURE, address=True
            )
        }
        self.assertEqual(
            [a["scope"] for a in links["lo0"]["addr_info"]],
            ["host", "host", "link"],
        )
        self.assertEqual(
            [a["scope"] for a in links["en0"]["addr_info"]],
            ["global", "link"],
        )

    def test_parse_ifconfig_links_operstate_and_carrier(self):
        links = {
            l["ifname"]: l
            for l in iproute2mac.parse_ifconfig_links(
                IFCONFIG_FIXTURE + IFCONFIG_NO_CARRIER_FIXTURE
            )
        }
        # media status: UP with a carrier
        self.assertEqual(links["en0"]["operstate"], "UP")
        self.assertEqual(links["en0"]["flags"][-1], "LOWER_UP")
        # no media status: UNKNOWN, RUNNING gives the carrier
        self.assertEqual(links["lo0"]["operstate"], "UNKNOWN")
        self.assertEqual(links["lo0"]["flags"][-1], "LOWER_UP")
        # UP without a carrier
        self.assertEqual(links["en1"]["operstate"], "DOWN")
        self.assertEqual(links["en1"]["flags"][-1], "NO-CARRIER")
        # administratively down: no carrier flag
        self.assertEqual(links["en2"]["operstate"], "DOWN")
        self.assertNotIn("NO-CARRIER", links["en2"]["flags"])
        self.assertNotIn("LOWER_UP", links["en2"]["flags"])


def completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


class TestExecuteCmd(unittest.TestCase):
    def run_cmd(self, cmd, res, quiet=False, euid=501, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("iproute2mac.QUIET", quiet),
            patch("iproute2mac.os.geteuid", return_value=euid),
            patch("iproute2mac.subprocess.run", return_value=res) as run,
            patch("sys.stdout", out),
            patch("sys.stderr", err),
        ):
            ret = iproute2mac.execute_cmd(cmd, **kwargs)
        return ret, run, out.getvalue(), err.getvalue()

    def test_quiet_on_success_when_requested(self):
        ret, _, out, err = self.run_cmd(
            [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
            completed(stdout="noise\n"),
            quiet=True,
        )
        self.assertTrue(ret)
        self.assertEqual((out, err), ("", ""))

    def test_prints_the_command_by_default(self):
        _, _, out, _ = self.run_cmd(
            [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
            completed(),
        )
        self.assertIn("Executing: /usr/bin/sudo /sbin/ifconfig en0 up", out)

    def test_failure_exits_with_2(self):
        with self.assertRaises(SystemExit) as ctx:
            self.run_cmd(
                [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
                completed(returncode=1, stderr="ifconfig: denied"),
            )
        self.assertEqual(ctx.exception.code, 2)

    def test_failure_returns_false_when_not_checked(self):
        # an expected failure is quiet only when IPROUTE2MAC_QUIET is set
        for quiet, expected in [(True, ""), (False, "ifconfig: denied\n")]:
            ret, _, _, err = self.run_cmd(
                [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
                completed(returncode=1, stderr="ifconfig: denied"),
                quiet=quiet,
                check=False,
            )
            self.assertFalse(ret)
            self.assertEqual(err, expected)

    def test_route_refusal_is_a_failure(self):
        # route(8) exits with 0 when the routing socket refuses the change
        res = completed(stderr="route: writing to routing socket: exists")
        with self.assertRaises(SystemExit) as ctx:
            self.run_cmd(
                [iproute2mac.SUDO, iproute2mac.ROUTE, "-n", "add", "x"], res
            )
        self.assertEqual(ctx.exception.code, 2)

    def test_runs_without_sudo_as_root(self):
        _, run, _, _ = self.run_cmd(
            [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
            completed(),
            euid=0,
        )
        self.assertEqual(
            run.call_args[0][0], [iproute2mac.IFCONFIG, "en0", "up"]
        )

    def test_rejects_an_empty_command(self):
        for cmd, euid in [([], 501), ([iproute2mac.SUDO], 0)]:
            with self.assertRaises(ValueError):
                self.run_cmd(cmd, completed(), euid=euid)


class TestIpModule(unittest.TestCase):
    def test_link_show_unknown_device_exits_with_1(self):
        err = io.StringIO()
        with (
            patch("ip.subprocess.run", return_value=completed(returncode=1)),
            patch("sys.stderr", err),
            self.assertRaises(SystemExit) as ctx,
        ):
            ip.do_link_show(
                ["dev", "nope0"], -1, False, False, "none", False, False
            )
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn('Device "nope0" does not exist.', err.getvalue())

    def test_link_show_prints_state_like_iproute2(self):
        buf = io.StringIO()
        with (
            patch(
                "ip.subprocess.run",
                return_value=completed(stdout=IFCONFIG_FIXTURE),
            ),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_link_show([], -1, False, False, "none", False, False)
        self.assertTrue(ok)
        out = buf.getvalue()
        self.assertIn(
            "6: en0: <UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST,LOWER_UP>"
            " mtu 1500 state UP",
            out,
        )
        self.assertIn("1: lo0: <UP,LOOPBACK,RUNNING,MULTICAST,LOWER_UP>", out)
        self.assertNotIn(" status ", out)

    def addr_show(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch(
                "ip.subprocess.run",
                return_value=completed(stdout=IFCONFIG_FIXTURE),
            ),
            patch("sys.stdout", out),
            patch("sys.stderr", err),
        ):
            ok = ip.do_addr_show(argv, -1, False, False, "none", False, False)
        return ok, out.getvalue(), err.getvalue()

    def test_addr_show_prints_the_scope(self):
        ok, out, _ = self.addr_show([])
        self.assertTrue(ok)
        self.assertIn("    inet 127.0.0.1/8 scope host", out)
        self.assertIn("    inet6 fe80::1/64 scope link", out)
        self.assertIn(
            "    inet 192.168.1.10/24 brd 192.168.1.255 scope global", out
        )

    def test_addr_show_to_prefix(self):
        ok, out, _ = self.addr_show(["to", "127.0.0.0/8"])
        self.assertTrue(ok)
        self.assertIn("inet 127.0.0.1/8", out)
        self.assertNotIn("inet6", out)
        self.assertNotIn("en0", out)

    def test_addr_show_to_invalid_prefix(self):
        with self.assertRaises(SystemExit) as ctx:
            self.addr_show(["to", "asdf"])
        self.assertEqual(ctx.exception.code, 1)
        self.assertFalse(self.addr_show(["dev", "lo0", "to"])[0])

    def test_link_stats_parses_netstat(self):
        with patch(
            "ip.subprocess.run",
            return_value=completed(stdout=NETSTAT_IBDN_FIXTURE),
        ):
            stats = ip.link_stats()
        self.assertEqual(sorted(stats), ["en0", "en1", "lo0"])
        self.assertEqual(
            stats["en0"],
            {
                "rx": {"bytes": 500000, "packets": 1000, "errors": 2},
                "tx": {
                    "bytes": 400000,
                    "packets": 900,
                    "errors": 1,
                    "dropped": 3,
                    "collisions": 0,
                },
            },
        )

    def test_link_stats_lines_like_iproute2(self):
        with patch(
            "ip.subprocess.run",
            return_value=completed(stdout=NETSTAT_IBDN_FIXTURE),
        ):
            lines = ip.link_stats_lines(ip.link_stats()["lo0"])
        self.assertEqual(
            lines,
            [
                "    RX:  bytes packets errors",
                "       2345678   12345      0 ",
                "    TX:  bytes packets errors dropped collsns",
                "       2345679   12346      0       0       0 ",
            ],
        )

    def test_stats_option_counts_for_ip_only(self):
        for flag in ["-s", "-stats", "-statistics"]:
            opts = iproute2mac.parse_cli_options(
                [flag, "-s", "link"], "ip", ip.do_help, allow_stats=True
            )
            self.assertEqual(opts["stats"], 2)
        with (
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            iproute2mac.parse_cli_options(["-s", "link"], "bridge", ip.do_help)
        self.assertEqual(ctx.exception.code, 255)

    def test_link_show_prints_stats(self):
        def fake_run(cmd, **kwargs):
            if cmd[0] == iproute2mac.NETSTAT:
                return completed(stdout=NETSTAT_IBDN_FIXTURE)
            return completed(stdout=IFCONFIG_FIXTURE)

        buf = io.StringIO()
        with (
            patch("ip.SHOW_STATS", 1),
            patch("ip.subprocess.run", side_effect=fake_run),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_link_show(
                ["dev", "lo0"], -1, False, False, "none", False, False
            )
        self.assertTrue(ok)
        out = buf.getvalue().splitlines()
        rx = out.index("    RX:  bytes packets errors")
        self.assertTrue(out[rx - 1].startswith("    link/loopback"))
        self.assertEqual(out[rx + 1], "       2345678   12345      0 ")

    def test_route_replace_adds_when_delete_fails_and_preserves_blackhole(
        self,
    ):
        calls = []

        def fake_exec(cmd, check=True):
            calls.append((cmd, check))
            return "delete" not in cmd

        with patch("ip.execute_cmd", side_effect=fake_exec):
            ok = ip.do_route_replace(["blackhole", "192.0.2.0/24"], -1)
        self.assertTrue(ok)
        self.assertEqual(
            calls,
            [
                (
                    [
                        "/usr/bin/sudo",
                        "/sbin/route",
                        "-n",
                        "delete",
                        "192.0.2.0/24",
                    ],
                    False,
                ),
                (
                    [
                        "/usr/bin/sudo",
                        "/sbin/route",
                        "-n",
                        "add",
                        "192.0.2.0/24",
                        "127.0.0.1",
                        "-blackhole",
                    ],
                    True,
                ),
            ],
        )

    def test_route_list_strips_ipv6_host_scope(self):
        netstat_out = (
            "Routing tables\n\nInternet6:\n"
            "Destination        Gateway        Flags  Netif Expire\n"
            "fe80::1%lo0        link#1         UHL    lo0\n"
        )
        fake_res = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=netstat_out, stderr=""
        )
        buf = io.StringIO()
        with (
            patch("ip.subprocess.run", return_value=fake_res),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_route_list([], 6, False, False, "none")
        self.assertTrue(ok)
        self.assertIn("fe80::1 dev lo0 scope link", buf.getvalue())

    def test_route_list_host_routes_without_prefix_length(self):
        netstat_out = (
            "Routing tables\n\nInternet:\n"
            "Destination        Gateway        Flags  Netif Expire\n"
            "1.1.1.1            10.0.23.2      UGHS   en0\n"
            "10.0.23/24         link#2         UC     en0\n"
        )
        fake_res = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=netstat_out, stderr=""
        )
        buf = io.StringIO()
        with (
            patch("ip.subprocess.run", return_value=fake_res),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_route_list(["1.1.1.1/32"], 4, False, False, "none")
        self.assertTrue(ok)
        self.assertEqual(buf.getvalue(), "1.1.1.1 via 10.0.23.2 dev en0\n")
        self.assertEqual(ip.host_route_dst("2001:db8::1/128"), "2001:db8::1")
        self.assertEqual(ip.host_route_dst("ff01:2::/32"), "ff01:2::/32")

    def test_route_list_ipv6_link_local_gateway(self):
        netstat_out = (
            "Routing tables\n\nInternet6:\n"
            "Destination        Gateway        Flags  Netif Expire\n"
            "2001:db8::/64      fe80::2%en1    UG1c   en1\n"
        )
        fake_res = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=netstat_out, stderr=""
        )
        buf = io.StringIO()
        with (
            patch("ip.subprocess.run", return_value=fake_res),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_route_list([], 6, False, False, "none")
        self.assertTrue(ok)
        self.assertIn("2001:db8::/64 via fe80::2 dev en1", buf.getvalue())

    def test_addr_add_and_del_validate_args(self):
        self.assertFalse(ip.do_addr_add(["10.0.0.1", "peer"], -1))
        self.assertFalse(
            ip.do_addr_add(["10.0.0.1", "dev", "en0", "extra"], -1)
        )
        self.assertFalse(ip.do_addr_del(["10.0.0.1", "notdev", "en0"], -1))

    def test_link_set_rejects_unknown_option(self):
        with patch("ip.perror") as mock_err:
            ok = ip.do_link_set(["dev", "en0", "mtus", "1500"], -1)
        self.assertFalse(ok)
        mock_err.assert_called_once()

    def test_link_set_factory_mac_stanza_parsing(self):
        fake_res = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=NETWORKSETUP_FIXTURE, stderr=""
        )
        with (
            patch("ip.subprocess.run", return_value=fake_res),
            patch("ip.execute_cmd", return_value=True) as mock_exec,
        ):
            ok = ip.do_link_set(["dev", "en0", "address", "factory"], -1)
        self.assertTrue(ok)
        mock_exec.assert_called_once_with(
            [
                "/usr/bin/sudo",
                "/sbin/ifconfig",
                "en0",
                "lladdr",
                "aa:bb:cc:dd:ee:ff",
            ]
        )

    def test_neigh_show_warns_once_on_hidden_mac(self):
        hidden_arp = (
            "? (192.0.2.1) at 2:0:0:0:0:0 on en0 ifscope [ethernet]\n"
            "? (192.0.2.2) at 2:0:0:0:0:0 on en0 ifscope [ethernet]\n"
        )
        for quiet, euid, expect_warn in [
            (False, 501, True),
            (True, 501, False),
            (False, 0, False),
        ]:
            out, err = io.StringIO(), io.StringIO()
            with (
                patch("ip.QUIET", quiet),
                patch("ip.os.geteuid", return_value=euid),
                patch(
                    "ip.subprocess.run",
                    return_value=completed(stdout=hidden_arp),
                ),
                patch("sys.stdout", out),
                patch("sys.stderr", err),
            ):
                self.assertTrue(ip.do_neigh_show([], 4, False, False, "none"))
            if expect_warn:
                self.assertEqual(err.getvalue().count("02:00:00:00:00:00"), 1)
            else:
                self.assertEqual(err.getvalue(), "")

    def test_neigh_show_handles_subprocess_error(self):
        fake_res = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="ndp failed"
        )
        with (
            patch("ip.subprocess.run", return_value=fake_res),
            patch("ip.perror") as mock_err,
        ):
            ok = ip.do_neigh_show([], 6, False, False, "none")
        self.assertFalse(ok)
        mock_err.assert_called_once_with("ndp failed")

    def test_neigh_flush_propagates_failure(self):
        def fake_run(cmd, **kwargs):
            if cmd[0] == iproute2mac.IFCONFIG:
                return completed(stdout="lo0 en0\n")
            return completed(
                stdout="? (192.0.2.5) at 2:0:0:0:0:5 on en0 ifscope "
                "[ethernet]\n"
            )

        with (
            patch("ip.subprocess.run", side_effect=fake_run),
            patch("ip.execute_cmd", return_value=False),
        ):
            self.assertFalse(ip.do_neigh_flush(["dev", "en0"], 4))


class TestIpAddr(unittest.TestCase):
    def run_ip(self, func, argv, stdout=IFCONFIG_LO_FIXTURE, af=-1, **kw):
        cmds = []

        def fake_exec(cmd, check=True):
            cmds.append(cmd)
            return True

        def fake_run(cmd, **kwargs):
            if cmd[0] == iproute2mac.SYSCTL:
                return completed(stdout="1\n")
            return completed(stdout=stdout)

        err = io.StringIO()
        with (
            patch("ip.execute_cmd", side_effect=fake_exec),
            patch("ip.subprocess.run", side_effect=fake_run),
            patch("sys.stderr", err),
        ):
            ret = func(argv, af, **kw)
        return ret, cmds, err.getvalue()

    def assert_exit(self, code, func, argv, **kw):
        with self.assertRaises(SystemExit) as ctx:
            self.run_ip(func, argv, **kw)
        self.assertEqual(ctx.exception.code, code)

    def test_not_implemented_exits_255(self):
        err = io.StringIO()
        with patch("sys.stderr", err), self.assertRaises(SystemExit) as ctx:
            iproute2mac.not_implemented("x", "macOS has no x")
        self.assertEqual(ctx.exception.code, 255)
        self.assertIn(
            '"x" is not implemented, macOS has no x.', err.getvalue()
        )

    def test_add_a_host_address(self):
        ret, cmds, _ = self.run_ip(ip.do_addr_add, ["192.0.2.5", "dev", "lo0"])
        self.assertTrue(ret)
        self.assertEqual(
            cmds,
            [
                [
                    iproute2mac.SUDO,
                    iproute2mac.IFCONFIG,
                    "lo0",
                    "add",
                    "192.0.2.5/32",
                ]
            ],
        )

    def test_add_an_existing_address_exits_2(self):
        self.assert_exit(2, ip.do_addr_add, ["192.0.2.201/32", "dev", "lo0"])

    def test_replace_and_change_like_linux(self):
        for verb in ["replace", "change"]:
            # an existing address and, like Linux, a missing one
            for local in ["192.0.2.201/32", "192.0.2.9/32"]:
                ret, cmds, _ = self.run_ip(
                    ip.do_addr_add, [local, "dev", "lo0"], verb=verb
                )
                self.assertTrue(ret)
                self.assertEqual(cmds[0][-2:], ["add", local])

    def test_add_ipv6_lifetimes_and_broadcast(self):
        _, cmds, _ = self.run_ip(
            ip.do_addr_add,
            [
                "2001:db8::5/64",
                "dev",
                "lo0",
                "valid_lft",
                "3600",
                "preferred_lft",
                "forever",
            ],
        )
        self.assertEqual(
            cmds[-1][-4:], ["add", "2001:db8::5/64", "vltime", "3600"]
        )
        _, cmds, _ = self.run_ip(
            ip.do_addr_add,
            ["192.0.2.7/24", "brd", "192.0.2.255", "dev", "lo0"],
        )
        self.assertEqual(cmds[-1][-2:], ["broadcast", "192.0.2.255"])

    def test_nodad_restores_the_dad_count(self):
        _, cmds, _ = self.run_ip(
            ip.do_addr_add, ["2001:db8::6/64", "dev", "lo0", "nodad"]
        )
        sysctl = [c[-1] for c in cmds if c[1] == iproute2mac.SYSCTL]
        self.assertEqual(
            sysctl,
            ["net.inet6.ip6.dad_count=0", "net.inet6.ip6.dad_count=1"],
        )

    def test_add_not_implemented_cases_exit_255(self):
        for extra in [
            ["valid_lft", "60"],
            ["noprefixroute"],
            ["label", "lo0:1"],
            ["scope", "link"],
        ]:
            self.assert_exit(
                255, ip.do_addr_add, ["192.0.2.8/32", "dev", "lo0"] + extra
            )
        ret, _, _ = self.run_ip(
            ip.do_addr_add, ["192.0.2.8/32", "dev", "lo0", "scope", "global"]
        )
        self.assertTrue(ret)

    def test_add_without_dev_exits_1(self):
        self.assert_exit(1, ip.do_addr_add, ["192.0.2.8/32"])

    def test_flush_by_scope_and_prefix(self):
        _, cmds, _ = self.run_ip(
            ip.do_addr_flush,
            ["dev", "lo0", "scope", "global", "to", "192.0.2.0/24"],
        )
        self.assertEqual(
            [c[3:] for c in cmds],
            [
                ["inet", "192.0.2.201", "delete"],
                ["inet", "192.0.2.202", "delete"],
            ],
        )
        _, cmds, _ = self.run_ip(ip.do_addr_flush, ["lo0", "scope", "254"])
        self.assertEqual([c[4] for c in cmds], ["127.0.0.1", "::1"])
        _, cmds, _ = self.run_ip(ip.do_addr_flush, ["lo0"], af=6)
        self.assertEqual(
            [c[4] for c in cmds], ["::1", "fe80::1", "2001:db8:ffff::1"]
        )

    def test_flush_errors(self):
        self.assert_exit(1, ip.do_addr_flush, [])
        self.assertFalse(
            self.run_ip(ip.do_addr_flush, ["lo0", "scope", "galaxy"])[0]
        )
        with (
            patch("ip.subprocess.run", return_value=completed(returncode=1)),
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            ip.do_addr_flush(["dev", "nope0"], -1)
        self.assertEqual(ctx.exception.code, 1)


class TestIpRoute(unittest.TestCase):
    def assert_exit(self, code, func, *args):
        with (
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            func(*args)
        self.assertEqual(ctx.exception.code, code)

    def test_parse_route(self):
        route = ip.parse_route(
            [
                "192.0.2.0/24",
                "nexthop",
                "via",
                "10.0.0.1",
                "dev",
                "en0",
                "src",
                "10.0.0.5",
                "mtu",
                "lock",
                "1400",
                "table",
                "main",
                "proto",
                "static",
            ],
            -1,
        )
        self.assertEqual(
            route,
            {
                "type": "unicast",
                "prefix": "192.0.2.0/24",
                "via": "10.0.0.1",
                "dev": "en0",
                "src": "10.0.0.5",
                "mtu_lock": True,
                "mtu": "1400",
                "inet6": False,
            },
        )
        self.assertEqual(
            ip.parse_route(["unreachable", "2001:db8::/32"], -1)["type"],
            "unreachable",
        )
        self.assertTrue(
            ip.parse_route(["default", "via", "fe80::1"], -1)["inet6"]
        )

    def test_parse_route_errors(self):
        for argv in [
            [],
            ["blackhole"],
            ["192.0.2.0/24", "nexthop", "via"],
            ["192.0.2.0/24", "mtu", "big"],
            ["192.0.2.0/24", "via"],
            ["192.0.2.0/24", "weight", "2"],
        ]:
            self.assertIsNone(ip.parse_route(argv, -1), argv)

    def test_parse_route_not_implemented_exits_255(self):
        for argv in [
            ["throw", "192.0.2.0/24"],
            ["192.0.2.0/24", "via", "10.0.0.1", "metric", "10"],
            ["192.0.2.0/24", "via", "10.0.0.1", "table", "100"],
            ["192.0.2.0/24", "via", "10.0.0.1", "proto", "bgp"],
            ["192.0.2.0/24", "via", "10.0.0.1", "onlink"],
        ]:
            self.assert_exit(255, ip.parse_route, argv, -1)

    def test_route_commands(self):
        cmd = ip.route_add_cmd(
            ip.parse_route(
                [
                    "2001:db8::/32",
                    "via",
                    "fe80::1",
                    "dev",
                    "en0",
                    "src",
                    "fe80::5",
                    "mtu",
                    "1400",
                ],
                -1,
            )
        )
        self.assertEqual(
            cmd[2:],
            [
                "-n",
                "add",
                "-inet6",
                "2001:db8::/32",
                "fe80::1%en0",
                "-ifp",
                "en0",
                "-ifa",
                "fe80::5",
                "-mtu",
                "1400",
            ],
        )
        cmd = ip.route_add_cmd(
            ip.parse_route(["192.0.2.0/24", "dev", "utun1"], -1)
        )
        self.assertEqual(cmd[-3:], ["192.0.2.0/24", "-interface", "utun1"])
        cmd = ip.route_add_cmd(
            ip.parse_route(["prohibit", "192.0.2.0/24"], -1)
        )
        self.assertEqual(cmd[-2:], ["127.0.0.1", "-reject"])
        cmd = ip.route_del_cmd(
            ip.parse_route(["192.0.2.0/24", "via", "10.0.0.1"], -1)
        )
        self.assertEqual(cmd[2:], ["-n", "delete", "192.0.2.0/24", "10.0.0.1"])
        self.assert_exit(
            255, ip.route_add_cmd, ip.parse_route(["192.0.2.0/24"], -1)
        )

    def test_route_change(self):
        calls = []

        def fake_exec(cmd, check=True):
            calls.append(cmd[3])
            return True

        with patch("ip.execute_cmd", side_effect=fake_exec):
            ip.do_route_change(["192.0.2.0/24", "via", "10.0.0.2"], -1)
            # route(8) cannot change the type of a route
            ip.do_route_change(["blackhole", "192.0.2.0/24"], -1)
        self.assertEqual(calls, ["change", "delete", "add"])

    def test_route_list_shows_unreachable(self):
        netstat_out = (
            "Routing tables\n\nInternet:\n"
            "Destination        Gateway            Flags        Netif Expire\n"
            "192.0.2/24         127.0.0.1          UGSRc          lo0\n"
        )
        buf = io.StringIO()
        with (
            patch(
                "ip.subprocess.run", return_value=completed(stdout=netstat_out)
            ),
            patch("sys.stdout", buf),
        ):
            ok = ip.do_route_list([], -1, False, False, "none")
        self.assertTrue(ok)
        self.assertEqual(buf.getvalue(), "unreachable 192.0.2.0/24\n")


class TestIpNeigh(unittest.TestCase):
    def setUp(self):
        self.cmds = []
        self.ndp = NDP_AN_FIXTURE
        self.route_dev = "feth0"

    def fake_run(self, cmd, **kwargs):
        if cmd[0] == iproute2mac.IFCONFIG:
            return completed(stdout="lo0 en0 feth0 feth1\n")
        if cmd[0] == iproute2mac.NDP:
            return completed(stdout=self.ndp)
        if cmd[0] == iproute2mac.ARP:
            return completed(stdout=ARP_AN_FIXTURE)
        return completed(stdout="  interface: %s\n" % self.route_dev)

    def fake_exec(self, cmd, check=True):
        self.cmds.append(cmd[1:])
        return True

    def run_ip(self, func, *args):
        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=self.fake_exec),
            patch("sys.stderr", io.StringIO()),
        ):
            return func(*args)

    def assert_exit(self, code, func, *args):
        with self.assertRaises(SystemExit) as ctx:
            self.run_ip(func, *args)
        self.assertEqual(ctx.exception.code, code)

    def test_mac_linux(self):
        self.assertEqual(ip.mac_linux("2:0:0:0:2:a"), "02:00:00:00:02:0a")
        self.assertEqual(ip.mac_linux("(incomplete)"), "(incomplete)")

    def test_neigh_list_states(self):
        neighs = self.run_ip(ip.neigh_list, -1)
        states = {
            nb["dst"]: (nb.get("lladdr"), nb["state"][0]) for nb in neighs
        }
        self.assertEqual(
            states,
            {
                # the address of macOS on lo0
                "fe80::1": (None, "PERMANENT"),
                "2001:db8:231::1": ("02:00:00:00:02:31", "PERMANENT"),
                "fe80::2": ("02:00:00:00:02:36", "STALE"),
                "192.0.2.232": ("02:00:00:00:02:32", "PERMANENT"),
                "192.0.2.233": ("02:00:00:00:02:37", "REACHABLE"),
                "192.0.2.240": (None, "INCOMPLETE"),
            },
        )
        router = [nb for nb in neighs if nb["dst"] == "fe80::2"][0]
        self.assertIn("router", router)

    def test_flush_keeps_the_permanent_entries(self):
        self.assertTrue(self.run_ip(ip.do_neigh_flush, ["dev", "feth0"], -1))
        self.assertEqual(
            self.cmds,
            [
                [iproute2mac.NDP, "-d", "fe80::2%feth0"],
                [iproute2mac.ARP, "-d", "192.0.2.233", "ifscope", "feth0"],
                [iproute2mac.ARP, "-d", "192.0.2.240", "ifscope", "feth0"],
            ],
        )
        self.assert_exit(1, ip.do_neigh_flush, [], -1)

    def test_add_change_replace_del_ipv4(self):
        self.run_ip(
            ip.do_neigh_modify,
            "add",
            [
                "192.0.2.9",
                "lladdr",
                "02:00:00:00:00:09",
                "dev",
                "feth0",
                "nud",
                "reachable",
            ],
            -1,
        )
        self.run_ip(
            ip.do_neigh_modify,
            "replace",
            ["192.0.2.232", "lladdr", "02:00:00:00:00:0a", "dev", "feth0"],
            -1,
        )
        self.run_ip(
            ip.do_neigh_modify, "del", ["192.0.2.232", "dev", "feth0"], -1
        )
        self.assertEqual(
            self.cmds,
            [
                [
                    iproute2mac.ARP,
                    "-s",
                    "192.0.2.9",
                    "02:00:00:00:00:09",
                    "temp",
                    "ifscope",
                    "feth0",
                ],
                [
                    iproute2mac.ARP,
                    "-s",
                    "192.0.2.232",
                    "02:00:00:00:00:0a",
                    "ifscope",
                    "feth0",
                ],
                [iproute2mac.ARP, "-d", "192.0.2.232", "ifscope", "feth0"],
            ],
        )

    def test_modify_errors(self):
        lladdr = ["lladdr", "02:00:00:00:00:09"]
        dev = ["dev", "feth0"]
        # like iproute2
        self.assert_exit(
            2, ip.do_neigh_modify, "add", ["192.0.2.232"] + lladdr + dev, -1
        )
        self.assert_exit(2, ip.do_neigh_modify, "del", ["192.0.2.9"] + dev, -1)
        self.assert_exit(
            2, ip.do_neigh_modify, "change", ["192.0.2.9"] + lladdr + dev, -1
        )
        self.assert_exit(255, ip.do_neigh_modify, "add", ["192.0.2.9"], -1)
        self.assert_exit(
            1,
            ip.do_neigh_modify,
            "add",
            ["192.0.2.9"] + lladdr + ["dev", "nope0"],
            -1,
        )
        # what macOS cannot do
        self.assert_exit(
            255, ip.do_neigh_modify, "add", ["192.0.2.9"] + dev, -1
        )
        self.assert_exit(
            255,
            ip.do_neigh_modify,
            "add",
            ["192.0.2.9"] + lladdr + dev + ["nud", "noarp"],
            -1,
        )
        self.assert_exit(
            255,
            ip.do_neigh_modify,
            "add",
            ["192.0.2.9"] + lladdr + dev + ["extern_learn"],
            -1,
        )

    def test_add_ipv6(self):
        added = NDP_AN_FIXTURE + (
            "2001:db8:231::5                 2:0:0:0:0:5       feth0 "
            "permanent R\n"
        )
        self.ndp = NDP_AN_FIXTURE
        calls = []

        def fake_exec(cmd, check=True):
            calls.append(cmd[1:])
            self.ndp = added
            return True

        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=fake_exec),
        ):
            self.assertTrue(
                ip.do_neigh_modify(
                    "add",
                    [
                        "2001:db8:231::5",
                        "lladdr",
                        "02:00:00:00:00:05",
                        "dev",
                        "feth0",
                    ],
                    -1,
                )
            )
        self.assertEqual(
            calls,
            [[iproute2mac.NDP, "-s", "2001:db8:231::5", "02:00:00:00:00:05"]],
        )
        # ndp(8) puts the neighbour on the interface of the route
        self.route_dev = "en0"
        self.assert_exit(
            255,
            ip.do_neigh_modify,
            "add",
            ["2001:db8:1::5", "lladdr", "02:00:00:00:00:05", "dev", "feth0"],
            -1,
        )

    def test_add_ipv6_hidden_lladdr(self):
        # macOS may use 02:00:00:00:00:00 to some processes, hidden MAC
        added = NDP_AN_FIXTURE + (
            "2001:db8:231::5                 2:0:0:0:0:0       feth0 "
            "permanent R\n"
        )
        self.ndp = NDP_AN_FIXTURE

        def fake_exec(cmd, check=True):
            self.ndp = added
            return True

        argv = ["2001:db8:231::5", "lladdr", "02:00:00:00:00:05"]
        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=fake_exec),
        ):
            self.assertTrue(
                ip.do_neigh_modify("add", argv + ["dev", "feth0"], -1)
            )

    def test_add_ipv6_retries_when_first_ndp_is_incomplete(self):
        expired = NDP_AN_FIXTURE + (
            "2001:db8:231::5                 2:0:0:0:0:5       feth0 "
            "expired   N\n"
        )
        permanent = NDP_AN_FIXTURE + (
            "2001:db8:231::5                 2:0:0:0:0:5       feth0 "
            "permanent R\n"
        )
        self.ndp = NDP_AN_FIXTURE
        calls = []

        def fake_exec(cmd, check=True):
            calls.append(cmd[1:])
            if cmd[2] == "-s":
                self.ndp = permanent if len(calls) > 1 else expired
            return True

        argv = ["2001:db8:231::5", "lladdr", "02:00:00:00:00:05"]
        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=fake_exec),
        ):
            self.assertTrue(
                ip.do_neigh_modify("add", argv + ["dev", "feth0"], -1)
            )
        self.assertEqual(
            calls,
            [
                [iproute2mac.NDP, "-s", "2001:db8:231::5", "02:00:00:00:00:05"],
                [iproute2mac.NDP, "-d", "2001:db8:231::5"],
                [iproute2mac.NDP, "-s", "2001:db8:231::5", "02:00:00:00:00:05"],
            ],
        )

    def test_add_ipv6_deletes_the_empty_clone(self):
        empty = NDP_AN_FIXTURE + (
            "fe80::5%feth0                   (incomplete)      feth0 "
            "permanent R\n"
        )
        full = NDP_AN_FIXTURE + (
            "fe80::5%feth0                   2:0:0:0:0:5       feth0 "
            "permanent R\n"
        )
        calls = []

        def fake_exec(cmd, check=True):
            calls.append(cmd[1:])
            self.ndp = empty if cmd[2] == "-s" else full
            return True

        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=fake_exec),
        ):
            ip.do_neigh_modify(
                "add",
                ["fe80::5", "lladdr", "02:00:00:00:00:05", "dev", "feth0"],
                -1,
            )
        self.assertEqual(
            calls,
            [
                [iproute2mac.NDP, "-s", "fe80::5%feth0", "02:00:00:00:00:05"],
                [iproute2mac.NDP, "-d", "fe80::5%feth0"],
            ],
        )


class TestState(unittest.TestCase):
    def setUp(self):
        for f in [iproute2mac.NAMES_FILE, iproute2mac.UNITS_FILE]:
            if os.path.exists(f):
                os.remove(f)

    def test_rundir_of_the_tests(self):
        self.assertEqual(iproute2mac.RUNDIR, STATE_DIR.name)

    def test_save_state_as_root(self):
        with patch("iproute2mac.os.geteuid", return_value=0):
            iproute2mac.save_state(iproute2mac.UNITS_FILE, {"a": "feth0"})
        self.assertEqual(
            iproute2mac.load_state(iproute2mac.UNITS_FILE), {"a": "feth0"}
        )
        self.assertFalse(os.path.exists(iproute2mac.UNITS_FILE + ".tmp"))
        self.assertEqual(
            os.stat(iproute2mac.UNITS_FILE).st_mode & 0o777, 0o644
        )

    def test_save_state_with_sudo_renames_a_temporary_file(self):
        path = iproute2mac.NAMES_FILE
        out = io.StringIO()
        with (
            patch("iproute2mac.QUIET", False),
            patch("iproute2mac.os.geteuid", return_value=501),
            patch("iproute2mac.subprocess.run") as run,
            patch("sys.stdout", out),
        ):
            iproute2mac.save_state(path, {})
        self.assertEqual(
            out.getvalue(),
            "Writing state (sudo): %s\n" % path,
        )
        cmds = [c.args[0] for c in run.call_args_list]
        self.assertEqual(
            cmds,
            [
                [iproute2mac.SUDO, "/bin/mkdir", "-p", iproute2mac.RUNDIR],
                [iproute2mac.SUDO, "/usr/bin/tee", path + ".tmp"],
                [iproute2mac.SUDO, "/bin/chmod", "644", path + ".tmp"],
                [iproute2mac.SUDO, "/bin/mv", "-f", path + ".tmp", path],
            ],
        )
        self.assertEqual(run.call_args_list[1].kwargs["input"], "{}\n")

    def test_names_load(self):
        with patch("iproute2mac.subprocess.run") as run:
            self.assertEqual(iproute2mac.names_load(), {})
        # nothing to run without a state
        run.assert_not_called()
        names = {
            "d0": {"ifname": "feth0", "kind": "dummy", "hidden": "feth1"},
            "gone0": {"ifname": "feth9", "kind": "dummy"},
        }
        with patch("iproute2mac.os.geteuid", return_value=0):
            iproute2mac.names_save(names)
        with patch(
            "iproute2mac.subprocess.run",
            return_value=completed(stdout="lo0 feth0 feth1\n"),
        ):
            names = iproute2mac.names_load()
        # the interfaces destroyed outside iproute2mac are gone
        self.assertEqual(list(names), ["d0"])
        self.assertEqual(iproute2mac.kernel_ifname("d0", names), "feth0")
        self.assertEqual(iproute2mac.kernel_ifname("en0", names), "en0")
        self.assertEqual(iproute2mac.ifname_aliases(names), {"feth0": "d0"})
        self.assertEqual(iproute2mac.hidden_ifnames(names), {"feth1"})


class TestIpLink(unittest.TestCase):
    def setUp(self):
        for f in [iproute2mac.NAMES_FILE, iproute2mac.UNITS_FILE]:
            if os.path.exists(f):
                os.remove(f)
        self.ifaces = {"lo0", "en0"}
        self.cmds = []
        self.fail = None
        self.ifconfig_out = {}

    def fake_run(self, cmd, **kwargs):
        if cmd == [iproute2mac.IFCONFIG, "-l"]:
            return completed(stdout=" ".join(sorted(self.ifaces)) + "\n")
        if cmd[:2] == [iproute2mac.IFCONFIG, "-v"]:
            return completed(stdout=IFCONFIG_FETH_FIXTURE)
        if cmd[0] == iproute2mac.NETSTAT:
            return completed(stdout=NETSTAT_FETH_FIXTURE)
        if cmd[0] == iproute2mac.IFCONFIG:
            return completed(stdout=self.ifconfig_out.get(cmd[1], ""))
        return completed()

    def fake_exec(self, cmd, check=True):
        cmd = cmd[1:]
        self.cmds.append(cmd)
        if self.fail and self.fail in cmd:
            if check:
                exit(2)
            return False
        if cmd[-1] == "create":
            self.ifaces.add(cmd[1])
        elif cmd[-1] == "destroy":
            self.ifaces.discard(cmd[1])
        return True

    def run_ip(self, func, *args):
        with (
            patch("ip.subprocess.run", side_effect=self.fake_run),
            patch("ip.execute_cmd", side_effect=self.fake_exec),
            patch("iproute2mac.os.geteuid", return_value=0),
            patch("sys.stderr", io.StringIO()),
        ):
            return func(*args)

    def assert_exit(self, code, func, *args):
        with self.assertRaises(SystemExit) as ctx:
            self.run_ip(func, *args)
        self.assertEqual(ctx.exception.code, code)

    def names(self):
        with patch("ip.subprocess.run", side_effect=self.fake_run):
            return iproute2mac.names_load()

    def test_add_dummy_with_a_hidden_peer(self):
        self.assertTrue(
            self.run_ip(ip.do_link_add, ["d0", "type", "dummy"], -1)
        )
        self.assertEqual(
            self.names(),
            {"d0": {"ifname": "feth0", "kind": "dummy", "hidden": "feth1"}},
        )
        self.assertEqual(
            self.cmds[:3],
            [
                [iproute2mac.IFCONFIG, "feth0", "create"],
                [iproute2mac.IFCONFIG, "feth1", "create"],
                [iproute2mac.IFCONFIG, "feth0", "peer", "feth1"],
            ],
        )
        # a random locally administered address
        lladdr = self.cmds[3]
        self.assertEqual(lladdr[:3], [iproute2mac.IFCONFIG, "feth0", "lladdr"])
        self.assertEqual(int(lladdr[3][:2], 16) & 0x03, 0x02)
        self.assert_exit(2, ip.do_link_add, ["d0", "type", "dummy"], -1)

    def test_add_veth_takes_the_first_free_peer_name(self):
        self.run_ip(
            ip.do_link_add, ["a", "type", "veth", "peer", "name", "veth1"], -1
        )
        # veth1 is taken, veth0 is free
        self.run_ip(ip.do_link_add, ["b", "type", "veth"], -1)
        self.assertEqual(self.names()["b"]["peer"], "veth0")
        self.run_ip(ip.do_link_add, ["c", "type", "veth"], -1)
        self.assertEqual(self.names()["c"]["peer"], "veth2")
        self.assertEqual(self.names()["veth2"]["peer"], "c")

    def test_del_by_the_macos_name_deletes_the_hidden_peer(self):
        self.run_ip(ip.do_link_add, ["d0", "type", "dummy"], -1)
        # the hidden peer cannot be deleted alone
        self.assert_exit(1, ip.do_link_del, ["feth1"], -1)
        self.cmds = []
        self.assertTrue(self.run_ip(ip.do_link_del, ["dev", "feth0"], -1))
        self.assertEqual(
            self.cmds,
            [
                [iproute2mac.IFCONFIG, "feth0", "destroy"],
                [iproute2mac.IFCONFIG, "feth1", "destroy"],
            ],
        )
        self.assertEqual(self.names(), {})
        self.assert_exit(1, ip.do_link_del, ["d0"], -1)

    def test_del_an_end_of_a_veth_deletes_the_pair(self):
        self.run_ip(
            ip.do_link_add, ["a", "type", "veth", "peer", "name", "b"], -1
        )
        self.run_ip(ip.do_link_del, ["b"], -1)
        self.assertEqual(self.names(), {})
        self.assertEqual(self.ifaces, {"lo0", "en0"})

    def test_a_failed_add_leaves_nothing(self):
        self.fail = "vlandev"
        self.assert_exit(
            2,
            ip.do_link_add,
            ["link", "en0", "name", "v100", "type", "vlan", "id", "100"],
            -1,
        )
        self.assertEqual(self.ifaces, {"lo0", "en0"})
        self.assertEqual(
            self.cmds[-1], [iproute2mac.IFCONFIG, "vlan0", "destroy"]
        )
        self.assertEqual(self.names(), {})
        # an unknown parent: nothing is created
        self.cmds = []
        self.assert_exit(
            1,
            ip.do_link_add,
            ["link", "nope0", "name", "v100", "type", "vlan", "id", "100"],
            -1,
        )
        self.assertEqual(self.cmds, [])

    def test_a_name_gets_its_former_interface(self):
        self.run_ip(ip.do_link_add, ["A", "type", "dummy"], -1)
        self.run_ip(ip.do_link_del, ["A"], -1)
        self.run_ip(ip.do_link_add, ["B", "type", "dummy"], -1)
        self.assertNotEqual(self.names()["B"]["ifname"], "feth0")
        self.run_ip(ip.do_link_add, ["A", "type", "dummy"], -1)
        self.assertEqual(self.names()["A"]["ifname"], "feth0")

    def test_not_implemented(self):
        for argv in [
            ["v0", "type", "vrf", "table", "10"],
            ["b0", "type", "bond", "mode", "active-backup"],
            ["br0", "type", "bridge", "stp_state", "1"],
            ["d0", "type", "dummy", "numtxqueues", "2"],
        ]:
            self.assert_exit(255, ip.do_link_add, argv, -1)
        self.assert_exit(
            255, ip.do_link_add, ["name", "x" * 16, "type", "dummy"], -1
        )
        self.assert_exit(255, ip.do_link_set, ["dev", "en0", "name", "x"], -1)
        self.assert_exit(255, ip.do_link_set, ["dev", "en0", "netns", "x"], -1)

    def test_set_master_and_nomaster(self):
        self.run_ip(ip.do_link_add, ["br0", "type", "bridge"], -1)
        self.run_ip(ip.do_link_add, ["d0", "type", "dummy"], -1)
        self.cmds = []
        self.ifconfig_out = {"bridge0": "\tmember: feth0 flags=3<LEARNING>\n"}
        # the options after master are done too
        self.assertTrue(
            self.run_ip(ip.do_link_set, ["d0", "master", "br0", "up"], -1)
        )
        self.assertTrue(self.run_ip(ip.do_link_set, ["d0", "nomaster"], -1))
        self.assertEqual(
            self.cmds,
            [
                [iproute2mac.IFCONFIG, "bridge0", "addm", "feth0"],
                [iproute2mac.IFCONFIG, "feth0", "up"],
                [iproute2mac.IFCONFIG, "bridge0", "deletem", "feth0"],
            ],
        )
        self.assert_exit(255, ip.do_link_set, ["d0", "master", "en0"], -1)

    def test_show_the_names(self):
        self.run_ip(ip.do_link_add, ["d0", "type", "dummy"], -1)
        out = io.StringIO()
        with patch("sys.stdout", out):
            ip.SHOW_STATS = 1
            try:
                self.run_ip(
                    ip.link_addr_show,
                    [],
                    -1,
                    False,
                    False,
                    "none",
                    False,
                    False,
                    False,
                )
            finally:
                ip.SHOW_STATS = 0
        lines = out.getvalue().splitlines()
        # the hidden peer is not shown
        self.assertNotIn("feth1", out.getvalue())
        self.assertRegex(lines[0], r"^20: d0: ")
        self.assertEqual(lines[-1], "    altname feth0")
        # the statistics of the macOS name
        self.assertIn("1000", lines[3])

    def test_names_in_route_addr_neigh(self):
        self.run_ip(ip.do_link_add, ["d0", "type", "dummy"], -1)
        route = self.run_ip(ip.parse_route, ["192.0.2.0/24", "dev", "d0"], -1)
        self.assertEqual(route["dev"], "feth0")
        self.assertEqual(self.run_ip(ip.neigh_dev, "d0"), "feth0")
        self.cmds = []
        self.run_ip(ip.do_addr_del, ["192.0.2.1/24", "dev", "d0"], -1)
        self.assertEqual(self.cmds[0][1], "feth0")

    def test_del_ignores_nonexistent_hidden_interface(self):
        self.ifaces.add("feth0")
        with patch("iproute2mac.os.geteuid", return_value=0):
            iproute2mac.names_save(
                {"d0": {"ifname": "feth0", "kind": "dummy", "hidden": "bogus;x"}}
            )
        self.assertTrue(self.run_ip(ip.do_link_del, ["d0"], -1))
        self.assertEqual(
            self.cmds, [[iproute2mac.IFCONFIG, "feth0", "destroy"]]
        )


class TestTc(unittest.TestCase):
    def setUp(self):
        for f in [iproute2mac.NAMES_FILE, tc.TC_FILE]:
            if os.path.exists(f):
                os.remove(f)
        self.cmds = []

    def fake_root(self, cmd, input=None):
        self.cmds.append(cmd if input is None else cmd + [input])
        return "Token : 42\n" if cmd == [tc.PFCTL, "-E"] else ""

    def run_tc(self, func, *args):
        with (
            patch("tc.root_cmd", side_effect=self.fake_root),
            patch("tc.socket.if_nametoindex", return_value=20),
            patch(
                "tc.subprocess.run",
                return_value=completed(stdout="lo0 en0\n"),
            ),
            patch("iproute2mac.os.geteuid", return_value=0),
            patch("sys.stderr", io.StringIO()),
        ):
            return func(*args)

    def assert_exit(self, code, func, *args):
        with self.assertRaises(SystemExit) as ctx:
            self.run_tc(func, *args)
        self.assertEqual(ctx.exception.code, code)

    def qdiscs(self):
        return tc.tc_load()["links"].get("en0", {}).get("qdiscs", [])

    def test_units(self):
        self.assertEqual(tc.parse_unit("10ms", tc.TIME_UNITS, "delay"), 10000)
        self.assertEqual(tc.parse_unit("1Mbit", tc.RATE_UNITS, "rate"), 1e6)
        self.assertEqual(tc.parse_unit("32kb", tc.SIZE_UNITS, "burst"), 32768)
        self.assertEqual(tc.format_time(20000), "20ms")
        self.assertEqual(tc.format_time(1500), "1500us")
        self.assertEqual(tc.format_rate(100000), "100Kbit")
        self.assert_exit(1, tc.parse_unit, "fast", tc.RATE_UNITS, "rate")

    def test_netem_and_tbf_options(self):
        self.assertEqual(
            tc.parse_netem(["delay", "10ms", "loss", "random", "1%"]),
            {"delay": 10000, "loss": 1.0},
        )
        self.assertEqual(
            tc.parse_tbf(
                ["rate", "1mbit", "burst", "10kb", "latency", "50ms"]
            ),
            {"rate": 1e6, "burst": 10240, "latency": 50000},
        )
        # what dummynet cannot do
        for argv in [
            ["delay", "10ms", "2ms"],
            ["loss", "1%", "25%"],
            ["loss", "state", "1"],
            ["duplicate", "1%"],
        ]:
            self.assert_exit(255, tc.parse_netem, argv)
        self.assert_exit(1, tc.parse_tbf, ["rate", "1mbit"])
        self.assert_exit(1, tc.parse_tbf, ["rate", "1mbit", "burst", "1kb"])

    def test_pipe_config(self):
        netem = {"kind": "netem", "params": {"delay": 10000, "loss": 1.0}}
        tbf = {
            "kind": "tbf",
            "params": {"rate": 1e5, "burst": 3036, "limit": 1518},
        }
        self.assertEqual(
            tc.pipe_config([netem, tbf]),
            ["bw", "100000", "delay", "10", "plr", "0.01", "queue", "2Kbytes"],
        )
        netem["params"]["delay"] = 1500
        self.assert_exit(255, tc.pipe_config, [netem])

    def test_add_change_delete(self):
        self.run_tc(
            tc.do_qdisc_modify,
            "add",
            ["dev", "en0", "root", "handle", "1:0", "netem", "delay", "10ms"],
        )
        self.run_tc(
            tc.do_qdisc_modify,
            "add",
            [
                "dev",
                "en0",
                "parent",
                "1:",
                "handle",
                "2",
                "tbf",
                "rate",
                "1mbit",
                "burst",
                "10kb",
                "limit",
                "10kb",
            ],
        )
        # like tc, a qdisc handle is its major
        self.assertEqual(
            [(q["kind"], q["handle"], q["parent"]) for q in self.qdiscs()],
            [("netem", "1:", "root"), ("tbf", "2:", "1:")],
        )
        pipe = "%d" % (tc.PIPE_BASE + 20)
        self.assertIn(
            [
                tc.PFCTL,
                "-a",
                tc.PF_ANCHOR,
                "-f",
                "-",
                "dummynet out quick on en0 all pipe %s\n" % pipe,
            ],
            self.cmds,
        )
        self.assertIn([tc.PFCTL, "-E"], self.cmds)
        self.assertEqual(tc.tc_load()["token"], "42")
        # like tc
        self.assert_exit(
            2,
            tc.do_qdisc_modify,
            "add",
            ["dev", "en0", "root", "netem", "delay", "20ms"],
        )
        self.assert_exit(
            2,
            tc.do_qdisc_modify,
            "change",
            [
                "dev",
                "en0",
                "root",
                "tbf",
                "rate",
                "1mbit",
                "burst",
                "1kb",
                "limit",
                "1kb",
            ],
        )
        self.assert_exit(
            255,
            tc.do_qdisc_modify,
            "replace",
            ["dev", "en0", "parent", "1:", "netem", "delay", "20ms"],
        )
        # deleting a qdisc deletes its child, and pf stops when no link has
        # a qdisc
        self.cmds = []
        self.run_tc(tc.do_qdisc_modify, "delete", ["dev", "en0", "root"])
        self.assertEqual(self.qdiscs(), [])
        self.assertEqual(
            self.cmds,
            [
                [tc.DNCTL, "pipe", pipe, "delete"],
                [tc.PFCTL, "-a", tc.PF_ANCHOR, "-F", "all"],
                [tc.PFCTL, "-X", "42"],
            ],
        )
        self.assert_exit(
            2, tc.do_qdisc_modify, "delete", ["dev", "en0", "root"]
        )

    def test_errors(self):
        self.assert_exit(
            1, tc.do_qdisc_modify, "add", ["root", "netem", "delay", "10ms"]
        )
        self.assert_exit(
            255, tc.do_qdisc_modify, "add", ["dev", "en0", "root", "prio"]
        )
        self.assert_exit(255, tc.do_filter, [], False, False)
        with (
            patch("tc.socket.if_nametoindex", side_effect=OSError),
            patch("tc.subprocess.run", return_value=completed()),
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            tc.do_qdisc_modify(
                "add", ["dev", "nope0", "root", "netem", "delay", "10ms"]
            )
        self.assertEqual(ctx.exception.code, 1)

    def test_show(self):
        self.run_tc(
            tc.do_qdisc_modify,
            "add",
            ["dev", "en0", "root", "netem", "delay", "10ms", "loss", "1%"],
        )
        out = io.StringIO()
        with patch("sys.stdout", out):
            self.run_tc(tc.do_qdisc_show, [], False, False)
        self.assertEqual(
            out.getvalue(),
            "qdisc netem 8001: dev en0 root delay 10ms loss 1%\n",
        )

    def test_tc_apply_ignores_non_numeric_token(self):
        state = {"token": "not-a-number", "links": {}}
        self.run_tc(tc.tc_apply, state)
        self.assertEqual(
            self.cmds, [[tc.PFCTL, "-a", tc.PF_ANCHOR, "-F", "all"]]
        )


class TestBridgeModule(unittest.TestCase):
    def test_bridge_invalid_color_mentions_bridge_not_ip(self):
        stderr = io.StringIO()
        with patch("sys.stderr", stderr), self.assertRaises(SystemExit) as ctx:
            bridge.main(["-color=bogus", "link"])
        self.assertEqual(ctx.exception.code, 255)
        self.assertIn("bridge -help", stderr.getvalue())


class TestSsModule(unittest.TestCase):
    def test_parse_netstat_unix_sockets(self):
        unix_only = ss.parse_netstat(
            NETSTAT_NA_FIXTURE, only_unix=True, show_all=True
        )
        self.assertEqual(len(unix_only), 2)
        self.assertEqual(unix_only[0]["netid"], "u_str")
        self.assertEqual(unix_only[0]["local_addr"], "/var/run/mDNSResponder")

    def test_parse_netstat_unix_with_other_sockets(self):
        def netids(**kwargs):
            res = ss.parse_netstat(
                NETSTAT_NA_FIXTURE, only_unix=True, show_all=True, **kwargs
            )
            return [s["netid"] for s in res]

        unix = ["u_str", "u_str"]
        self.assertEqual(netids(only_tcp=True), ["tcp4", "tcp4"] + unix)
        self.assertEqual(netids(only_udp=True), ["udp4", "udp6"] + unix)
        self.assertEqual(netids(ipv6_only=True), ["udp6"] + unix)

    def test_parse_netstat_default_skips_unix_and_headers(self):
        default_socks = ss.parse_netstat(NETSTAT_NA_FIXTURE)
        netids = [s["netid"] for s in default_socks]
        self.assertEqual(netids, ["tcp4", "udp4", "udp6"])
        self.assertEqual(default_socks[1]["state"], "UNCONN")

    def test_parse_netstat_listening_includes_bound_udp(self):
        listening = ss.parse_netstat(NETSTAT_NA_FIXTURE, listening_only=True)
        self.assertEqual(
            [(s["netid"], s["local_port"]) for s in listening],
            [("tcp4", "8080"), ("udp4", "5353")],
        )

    def test_parse_netstat_skips_kernel_tables(self):
        def netids(**kwargs):
            return [
                s["netid"]
                for s in ss.parse_netstat(NETSTAT_NAL_KERNEL_FIXTURE, **kwargs)
            ]

        self.assertEqual(netids(), ["tcp4", "udp46", "icm4", "icm6"])
        self.assertEqual(
            netids(show_all=True), ["tcp4", "udp46", "icm4", "icm6", "u_str"]
        )
        self.assertEqual(netids(ipv4_only=True), ["tcp4", "udp46", "icm4"])
        self.assertEqual(netids(ipv6_only=True), ["udp46", "icm6"])

    def test_ss_prints_full_ipv6_addresses(self):
        def netstat(cmd, **kwargs):
            if any("l" in arg for arg in cmd[1:]):
                return completed(stdout=NETSTAT_NAL_INET6_FIXTURE)
            return completed(stdout=NETSTAT_NA_INET6_FIXTURE)

        local = "2001:db8:1234:5678:9abc:def0:1234:5678"
        peer = "2001:db8:1234:5678:9abc:def0:1234:9999"
        with (
            patch.object(ss.subprocess, "run", side_effect=netstat),
            patch("sys.stdout", io.StringIO()) as out,
        ):
            self.assertTrue(ss.main(["-n", "-a", "-H"]))
        self.assertEqual(
            [line.split("\t")[4:] for line in out.getvalue().splitlines()],
            [
                [local + ":40001", peer + ":49163"],
                [local + ":40001", "*:*"],
                [local + ":40003", "*:*"],
            ],
        )

    def test_parse_netstat_several_protocols(self):
        def netids(**kwargs):
            res = ss.parse_netstat(NETSTAT_NA_FIXTURE, show_all=True, **kwargs)
            return [s["netid"] for s in res]

        tcp = netids(only_tcp=True)
        udp = netids(only_udp=True)
        self.assertTrue(tcp and udp)
        self.assertCountEqual(netids(only_tcp=True, only_udp=True), tcp + udp)

    def test_ss_filter_on_ports(self):
        sockets = ss.parse_netstat(NETSTAT_NA_FIXTURE, listening_only=True)
        keep = ss.parse_filter(["sport", "=", ":5353"])
        self.assertEqual([s["netid"] for s in sockets if keep(s)], ["udp4"])
        keep = ss.parse_filter(["sport = :5353"])
        self.assertEqual([s["netid"] for s in sockets if keep(s)], ["udp4"])
        keep = ss.parse_filter(
            ["sport", "!=", ":5353", "and", "dport", "eq", "*"]
        )
        self.assertIsNone(keep)
        keep = ss.parse_filter(["sport", "ne", ":5353"])
        self.assertEqual(
            [s["local_port"] for s in sockets if keep(s)], ["8080"]
        )
        self.assertIsNone(ss.parse_filter(["sport", "=", "127.0.0.1:5353"]))
        self.assertIsNone(ss.parse_filter(["src", "192.0.2.1"]))

    def test_ss_socket_fields_of_libproc(self):
        self.assertEqual(ss.socket_port(0xC80E), 3784)
        self.assertEqual(ss.socket_port(0), "*")
        v4 = bytes(12) + bytes([192, 0, 2, 1])
        self.assertEqual(ss.socket_address(v4, True), "192.0.2.1")
        self.assertEqual(ss.socket_address(bytes(16), True), "*")
        scoped = bytes.fromhex("fe800004000000000000000000000001")
        self.assertEqual(ss.socket_address(scoped, False), "fe80::1")

    def test_ss_processes(self):
        sockets = ss.parse_netstat(NETSTAT_NA_FIXTURE, listening_only=True)
        key = ss.socket_key(sockets[1])
        self.assertEqual(key, ("udp4", "*", "5353", "*", "*"))
        users = {key: [[("mDNSResponder", 42, 7)]]}
        with patch.object(ss, "socket_users", return_value=users):
            ss.add_users(sockets)
        self.assertNotIn("users", sockets[0])
        self.assertTrue(
            ss.format_socket_line(sockets[1], None).endswith(
                'users:(("mDNSResponder",pid=42,fd=7))'
            )
        )

    @unittest.skipUnless(sys.platform == "darwin", "macOS libproc test")
    def test_ss_socket_users_real_socket(self):
        with std_socket.socket(
            std_socket.AF_INET, std_socket.SOCK_STREAM
        ) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            port = str(sock.getsockname()[1])
            users = ss.socket_users()
            owners = users.get(("tcp4", "127.0.0.1", port, "*", "*"), [])
            flat = [entry for group in owners for entry in group]
            self.assertTrue(
                any(
                    pid == os.getpid() and fd == sock.fileno()
                    for _, pid, fd in flat
                ),
                f"Expected current process pid/fd for port {port}, got {owners}",
            )

    def test_ss_warns_when_internet_connections_missing(self):
        hidden_out = (
            "Active LOCAL (UNIX) domain sockets\n"
            "Address Type Recv-Q Send-Q Inode Conn Refs Nextref Addr\n"
        )
        res = subprocess.CompletedProcess(
            ["netstat", "-nal"], 0, stdout=hidden_out, stderr=""
        )

        # Non-root without Internet connections header emits warning
        with (
            patch.object(ss, "QUIET", False),
            patch.object(ss.os, "geteuid", return_value=501),
            patch.object(ss.subprocess, "run", return_value=res),
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertTrue(ss.main(["-tulpn"]))
        self.assertIn("hiding Internet sockets", err.getvalue())

        # Suppressed when QUIET is enabled
        with (
            patch.object(ss, "QUIET", True),
            patch.object(ss.os, "geteuid", return_value=501),
            patch.object(ss.subprocess, "run", return_value=res),
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertTrue(ss.main(["-tulpn"]))
        self.assertEqual(err.getvalue(), "")

        # Suppressed when running as root
        with (
            patch.object(ss, "QUIET", False),
            patch.object(ss.os, "geteuid", return_value=0),
            patch.object(ss.subprocess, "run", return_value=res),
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertTrue(ss.main(["-tulpn"]))
        self.assertEqual(err.getvalue(), "")

        # Suppressed when only Unix sockets are requested
        with (
            patch.object(ss, "QUIET", False),
            patch.object(ss.os, "geteuid", return_value=501),
            patch.object(ss.subprocess, "run", return_value=res),
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertTrue(ss.main(["-x"]))
        self.assertEqual(err.getvalue(), "")

    def test_ss_unimplemented_flags_exit_255(self):
        with (
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            ss.main(["-r"])
        self.assertEqual(ctx.exception.code, 255)


if __name__ == "__main__":
    unittest.main()
