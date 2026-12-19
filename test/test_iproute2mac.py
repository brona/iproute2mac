#!/usr/bin/env python3
"""Unit tests for iproute2mac using recorded macOS command output fixtures."""

import io
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

import bridge  # noqa: E402
import ip  # noqa: E402
import iproute2mac  # noqa: E402
import ss  # noqa: E402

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
    def run_cmd(self, cmd, res, verbose=False, euid=501, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("iproute2mac.VERBOSE", verbose),
            patch("iproute2mac.os.geteuid", return_value=euid),
            patch("iproute2mac.subprocess.run", return_value=res) as run,
            patch("sys.stdout", out),
            patch("sys.stderr", err),
        ):
            ret = iproute2mac.execute_cmd(cmd, **kwargs)
        return ret, run, out.getvalue(), err.getvalue()

    def test_quiet_on_success_without_terminal(self):
        ret, _, out, err = self.run_cmd(
            [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
            completed(stdout="noise\n"),
        )
        self.assertTrue(ret)
        self.assertEqual((out, err), ("", ""))

    def test_verbose_prints_the_command(self):
        _, _, out, _ = self.run_cmd(
            [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
            completed(),
            verbose=True,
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
        # an expected failure is quiet, unless verbose
        for verbose, expected in [(False, ""), (True, "ifconfig: denied\n")]:
            ret, _, _, err = self.run_cmd(
                [iproute2mac.SUDO, iproute2mac.IFCONFIG, "en0", "up"],
                completed(returncode=1, stderr="ifconfig: denied"),
                verbose=verbose,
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

    def test_ss_unimplemented_flags_exit_255(self):
        with (
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as ctx,
        ):
            ss.main(["-r"])
        self.assertEqual(ctx.exception.code, 255)


if __name__ == "__main__":
    unittest.main()
