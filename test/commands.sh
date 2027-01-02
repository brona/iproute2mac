#!/bin/sh

set -uex
rundir=$(cd -P -- "$(dirname -- "$0")" && printf '%s\n' "$(pwd -P)")

ip_cmd="$rundir"/../src/ip.py
bridge_cmd="$rundir"/../src/bridge.py
ss_cmd="$rundir"/../src/ss.py
tc_cmd="$rundir"/../src/tc.py
ip_prefix=192.0.2
ip_dest=$ip_prefix.99/32
ip_via=$ip_prefix.98

# placeholders for cleanup()
feths=/tmp/iproute2mac-test.feths

feth_create() {
	dev=$(sudo ifconfig feth create) || return 1
	echo "$dev" >>"$feths"
	echo "$dev"
}

cleanup() (
	{ set +ex; } 2>/dev/null
	for link in $($ip_cmd -br link show | awk '/^ipr2m/ {print $1}'); do
		$tc_cmd qdisc del dev "$link" root >/dev/null 2>&1
		$ip_cmd link del "$link" >/dev/null 2>&1
	done
	if [ -f "$feths" ]; then
		for dev in $(cat "$feths"); do
			if ifconfig "$dev" >/dev/null 2>&1; then
				sudo ifconfig "$dev" destroy
			fi
		done
		rm -f "$feths"
	fi
	$ip_cmd -4 addr flush dev lo0 to $ip_prefix.0/24 >/dev/null 2>&1
	$ip_cmd -6 addr flush dev lo0 scope global to 2001:db8:ffff::/64 \
		>/dev/null 2>&1
	for i in 1 2 3; do
		sudo route -n delete $ip_dest >/dev/null 2>&1
	done
	if [ -n "${IPROUTE2MAC_RUNDIR:-}" ] && [ -d "$IPROUTE2MAC_RUNDIR" ]; then
		sudo rm -rf "$IPROUTE2MAC_RUNDIR"
	fi
	rm -f /tmp/iproute2mac-test.err
)

cleanup
export IPROUTE2MAC_RUNDIR=$(mktemp -d /tmp/iproute2mac-test.XXXXXX)
trap cleanup EXIT
trap 'exit 1' INT TERM

# what remains is not from this test: stop instead of changing it
if netstat -rn -f inet | grep "^$ip_prefix[ ./]"; then
	echo "$0: $ip_prefix.0/24 is in use, see the routes above" >&2
	exit 1
fi
if $ip_cmd -br link show | grep '^ipr2m'; then
	echo "$0: links named ipr2m* remain, see above" >&2
	exit 1
fi

# basics

$ip_cmd -V
$bridge_cmd -V
$ss_cmd -V

$ip_cmd --V
$bridge_cmd --V

$ip_cmd -color -V
$ip_cmd -color=always -V
$ip_cmd -color=auto -V
$ip_cmd -color=never -V

$bridge_cmd -color -V
$bridge_cmd -color=always -V
$bridge_cmd -color=auto -V
$bridge_cmd -color=never -V

$ss_cmd -c -V
$ss_cmd --color=always -V
$ss_cmd --color=auto -V
$ss_cmd --color=never -V

! $ip_cmd help || exit 1
! $bridge_cmd help || exit 1
! $ss_cmd help || exit 1

$ip_cmd help 2>&1 >/dev/null | grep -i "Usage: ip "
$bridge_cmd help 2>&1 >/dev/null | grep -i "Usage: bridge "
$ss_cmd -h | grep -i "Usage: ss "

! $ip_cmd asdf sh || exit 1
! $bridge_cmd asdf sh || exit 1
! $ss_cmd asdf sh || exit 1

! $ip_cmd -M route sh || exit 1
! $bridge_cmd -N link sh || exit 1
! $ss_cmd -X socket sh || exit 1

# route

! $ip_cmd route help || exit 1

$ip_cmd route help 2>&1 >/dev/null | grep -i "Usage: ip route"

$ip_cmd route

$ip_cmd route show

$ip_cmd route show default

$ip_cmd route show exact default

! $ip_cmd route show match unimplemented || exit 1

$ip_cmd -c route show

$ip_cmd -j route show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -4 route show

$ip_cmd -4 -j route show | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -4 -j -p route show | tee | grep '"dev": "lo0"'

$ip_cmd -6 route show

$ip_cmd -c -6 route show

$ip_cmd -6 -j route show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -j -p -6 route show | grep "fe80::/64"

$ip_cmd ro sho

$ip_cmd r s

# A closed downstream pipe (e.g. `ip route | head`) must not print a
# BrokenPipeError traceback. Route output must exceed the pipe buffer
# for the writer to actually receive SIGPIPE.
sigpipe_stderr=$(mktemp)
$ip_cmd route 2>"$sigpipe_stderr" | head -n 1 >/dev/null
! test -s "$sigpipe_stderr" || exit 1
rm -f "$sigpipe_stderr"

! $ip_cmd r asdf || exit 1

## get

$ip_cmd rou get 127.0.0.1

$ip_cmd -c rou get 127.0.0.1

## add/delete

# prints the command being run by default, silent on success with IPROUTE2MAC_QUIET=1
$ip_cmd route add $ip_dest via $ip_via | grep "^Executing: "
netstat -anr | grep "$ip_dest" | grep "$ip_via"

$ip_cmd route delete $ip_dest via $ip_via
! netstat -anr | grep "$ip_dest" || exit 1

test -z "$(IPROUTE2MAC_QUIET=1 $ip_cmd route add $ip_dest via $ip_via)"
netstat -anr | grep "$ip_dest" | grep "$ip_via"

# exit status 2 when the change is refused, without the usage
set +e
$ip_cmd route add $ip_dest via $ip_via 2>/tmp/iproute2mac-test.err
rc=$?
set -e
test $rc -eq 2
! grep -i "usage" /tmp/iproute2mac-test.err || exit 1
rm -f /tmp/iproute2mac-test.err

$ip_cmd route delete $ip_dest via $ip_via
! netstat -anr | grep "$ip_dest" || exit 1

$ip_cmd ro add $ip_dest via $ip_via
netstat -anr | grep "$ip_dest" | grep "$ip_via"

$ip_cmd rou de $ip_dest via $ip_via
! netstat -anr | grep "$ip_dest" || exit 1


## add/show/delete blackhole

$ip_cmd route add blackhole $ip_dest
netstat -anr | grep "$ip_dest" | grep "B"

$ip_cmd -c ro show

ip_host=${ip_dest%/32}
$ip_cmd ro sh | grep -E "^blackhole $ip_host$"

$ip_cmd route delete blackhole $ip_dest
! netstat -anr | grep "$ip_dest" || exit 1

## unreachable and prohibit (macOS reject routes)

$ip_cmd route add unreachable $ip_dest
netstat -anr | grep "$ip_dest" | grep "R"
$ip_cmd route show $ip_dest | grep -x "unreachable $ip_host"
$ip_cmd route del unreachable $ip_dest
! netstat -anr | grep "$ip_dest" || exit 1

$ip_cmd route add prohibit $ip_dest
netstat -anr | grep "$ip_dest" | grep "R"
$ip_cmd route del $ip_dest
! netstat -anr | grep "$ip_dest" || exit 1

## replace creates a missing route, change modifies it

test -z "$(IPROUTE2MAC_QUIET=1 $ip_cmd route replace $ip_dest via $ip_via 2>&1)"
netstat -anr | grep "$ip_dest" | grep "$ip_via"
$ip_cmd route replace $ip_dest via $ip_prefix.97
netstat -anr | grep "$ip_dest" | grep "$ip_prefix.97"
$ip_cmd route change $ip_dest via $ip_via
netstat -anr | grep "$ip_dest" | grep "$ip_via"
$ip_cmd route del $ip_dest
! netstat -anr | grep "$ip_dest" || exit 1

## attributes

$ip_cmd route add $ip_dest via $ip_via mtu 1300 table main proto static
route -n get $ip_prefix.99 | grep -E "^ +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+ +[0-9]+ +1300 "
$ip_cmd route del $ip_dest

$ip_cmd route add $ip_dest dev lo0 src 127.0.0.1
netstat -anr | grep "$ip_dest" | grep "lo0"
$ip_cmd route del $ip_dest

# no metric, no other table, nothing done
set +e
$ip_cmd route add $ip_dest via $ip_via metric 10 2>/tmp/iproute2mac-test.err
rc=$?
set -e
test $rc -eq 255
grep 'not implemented' /tmp/iproute2mac-test.err
rm -f /tmp/iproute2mac-test.err
! $ip_cmd route add $ip_dest via $ip_via table 100 || exit 1
! $ip_cmd route add $ip_dest nexthop via || exit 1
! netstat -anr | grep "$ip_dest" || exit 1

# address

$ip_cmd addr help 2>&1 >/dev/null | grep "Usage: ip addr"

$ip_cmd address

$ip_cmd address show

$ip_cmd address show up | grep '127.0.0.1'

$ip_cmd address show dev lo0 up  | grep '127.0.0.1'

$ip_cmd -c address show

$ip_cmd -o address show

$ip_cmd -j addr show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -4 addr show

$ip_cmd -4 -j addr show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -4 -j -p addr show dev lo0 | grep '"local": "127.0.0.1"'

$ip_cmd -6 addr show

$ip_cmd -6 -j addr show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -j -p -6 addr show dev lo0 | grep '"local": "::1"'

$ip_cmd -4 addr show dev lo0 | grep 'inet 127.0.0.1/8 scope host'

$ip_cmd -6 addr show dev lo0 | grep 'inet6 ::1/128 scope host'

$ip_cmd -6 addr show dev lo0 | grep 'inet6 fe80::1/64 scope link'

$ip_cmd -j -p -6 addr show dev lo0 | grep '"scope": "link"'

$ip_cmd addr show dev lo0 to 127.0.0.0/8 | grep 'inet 127.0.0.1/8'

! $ip_cmd addr show dev lo0 to 127.0.0.0/8 | grep 'inet6' || exit 1

$ip_cmd -6 addr show to ::1/128 | grep 'inet6 ::1/128'

! $ip_cmd -6 addr show to ::1/128 | grep 'fe80::' || exit 1

$ip_cmd -j addr show to 127.0.0.1 | grep '"local":"127.0.0.1"'

test -z "$($ip_cmd addr show dev lo0 to 192.0.2.0/24)"

! $ip_cmd addr show to asdf || exit 1

! $ip_cmd addr show dev lo0 to || exit 1

$ip_cmd ad sho

$ip_cmd a s

! $ip_cmd addr asdf || exit 1

## flush

$ip_cmd addr add 192.0.2.201/32 dev lo0
$ip_cmd addr add 192.0.2.202/32 dev lo0
$ip_cmd -6 addr add 2001:db8:ffff::1/128 dev lo0
$ip_cmd addr show dev lo0 | grep 'inet 192.0.2.201/32'

$ip_cmd -4 addr flush lo0 to 192.0.2.201/32
! $ip_cmd addr show dev lo0 | grep '192.0.2.201' || exit 1
$ip_cmd addr show dev lo0 | grep 'inet 192.0.2.202/32'

$ip_cmd addr flush dev lo0 scope global to 192.0.2.0/24
! $ip_cmd addr show dev lo0 | grep '192.0.2.202' || exit 1

$ip_cmd -6 addr flush dev lo0 scope link to 2001:db8:ffff::/64
$ip_cmd addr show dev lo0 | grep 'inet6 2001:db8:ffff::1/128'

$ip_cmd -6 addr flush dev lo0 scope global to 2001:db8:ffff::/64
! $ip_cmd addr show dev lo0 | grep '2001:db8:ffff::1' || exit 1
$ip_cmd addr show dev lo0 | grep 'inet 127.0.0.1/8'

! $ip_cmd addr flush || exit 1

! $ip_cmd addr flush dev iproute2mac0 || exit 1

## add, change, replace

kdev=$(feth_create)
sudo ifconfig $kdev up
# a host address without a prefix length, like iproute2
$ip_cmd addr add 192.0.2.241 dev $kdev
$ip_cmd addr show dev $kdev | grep 'inet 192.0.2.241/32'
! $ip_cmd addr add 192.0.2.241/32 dev $kdev || exit 1
$ip_cmd addr replace 192.0.2.241/32 dev $kdev
$ip_cmd addr add 192.0.2.242/24 brd 192.0.2.127 dev $kdev
$ip_cmd addr show dev $kdev | grep 'inet 192.0.2.242/24 brd 192.0.2.127'
$ip_cmd addr add 192.0.2.243/32 dev $kdev scope global

dad_count=$(sysctl -n net.inet6.ip6.dad_count)
$ip_cmd -6 addr add 2001:db8:241::1/64 dev $kdev nodad
ifconfig $kdev | grep '2001:db8:241::1 '
! ifconfig $kdev | grep '2001:db8:241::1 .*tentative' || exit 1
test "$(sysctl -n net.inet6.ip6.dad_count)" = "$dad_count"
$ip_cmd -6 addr change 2001:db8:241::1/64 dev $kdev preferred_lft 0 valid_lft 3600
ifconfig -L $kdev | grep -E '2001:db8:241::1 .*pltime 0 vltime (3600|359[0-9])'

! $ip_cmd addr add 192.0.2.244/32 dev $kdev scope link || exit 1
! $ip_cmd addr add 192.0.2.244/32 dev $kdev noprefixroute || exit 1
! $ip_cmd addr add 192.0.2.244/32 dev $kdev valid_lft 60 || exit 1
! $ip_cmd addr show dev $kdev | grep 192.0.2.244 || exit 1
! $ip_cmd addr add 192.0.2.244/32 dev ipr2mnone0 || exit 1
! $ip_cmd addr add 192.0.2.244/32 || exit 1
sudo ifconfig $kdev destroy

## brief format tests

# Test basic -br addr show
$ip_cmd -br addr show | grep -E "^lo[0-9]* +[A-Z]+ +"

# Test -br a shorthand
$ip_cmd -br a | grep -E "^lo[0-9]* +[A-Z]+ +"

# Test -br with specific device
$ip_cmd -br addr show dev lo0 | grep -E "^lo0 +[A-Z]+ +"

# Test -br with -4 (IPv4 only)
$ip_cmd -4 -br addr show | grep -E "^lo[0-9]* +[A-Z]+ +" | grep "127.0.0.1"

# Test -br with -6 (IPv6 only)
$ip_cmd -6 -br addr show | grep -E "^lo[0-9]* +[A-Z]+ +" | grep "::1"

# Test -br with -j (JSON output should override brief)
$ip_cmd -br -j addr show | perl -MJSON -e 'decode_json(<STDIN>)'

# Test order: -br before command
$ip_cmd -br addr show | grep -E "^lo[0-9]* +[A-Z]+ +"


# link

$ip_cmd link help 2>&1 >/dev/null | grep "Usage: ip link"

$ip_cmd lin hel 2>&1 >/dev/null | grep "Usage: ip link"

$ip_cmd -c link show

$ip_cmd -o link show

$ip_cmd link

$ip_cmd link show | grep mtu

$ip_cmd link show up | grep lo0

$ip_cmd link show dev lo0 up | grep lo0

$ip_cmd -j link show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -j -p link show dev lo0 | grep '"link_type": "loopback"'

$ip_cmd link show dev lo0 | grep -E '^1: lo0: <.*LOWER_UP.*> mtu [0-9]+ state UNKNOWN$'

$ip_cmd -j link show dev lo0 | grep '"LOWER_UP"'

! $ip_cmd link show | grep ' status ' || exit 1

$ip_cmd li sho | grep mtu

$ip_cmd li ls | grep mtu

$ip_cmd lin lst | grep mtu

! $ip_cmd l s || exit 1

! $ip_cmd link asdf || exit 1

set +e
$ip_cmd link show dev iproute2mac0 2>/tmp/iproute2mac-test.err
rc=$?
set -e
test $rc -eq 1
grep -x 'Device "iproute2mac0" does not exist.' /tmp/iproute2mac-test.err
rm -f /tmp/iproute2mac-test.err

## statistics

$ip_cmd -s link show dev lo0 | grep -E '^    RX:  +bytes +packets +errors$'
$ip_cmd -s link show dev lo0 | grep -E '^    TX:  +bytes +packets +errors +dropped +collsns$'
$ip_cmd -s link show dev lo0 | grep -A1 'RX:' | tail -1 | grep -E '^ +[0-9]+ +[0-9]+ +[0-9]+ $'
$ip_cmd -stats link show dev lo0 | grep 'RX:'
$ip_cmd -s addr show dev lo0 | grep 'TX:'
$ip_cmd -j -s link show dev lo0 | grep -E '"stats64":\{"rx":\{"bytes":[0-9]+,"packets":[0-9]+,"errors":[0-9]+\},"tx":\{"bytes":[0-9]+,'
! $ip_cmd link show dev lo0 | grep 'RX:' || exit 1

## add/del, master

nfeth=$(ifconfig -l | tr ' ' '\n' | grep -c '^feth' || true)
$ip_cmd link add ipr2mdummy0 type dummy
$ip_cmd link show dev ipr2mdummy0 | grep -E '^[0-9]+: ipr2mdummy0: <.*> mtu 1500 state DOWN$'
$ip_cmd link show dev ipr2mdummy0 | grep -E '^    altname feth[0-9]+$'
$ip_cmd -j link show dev ipr2mdummy0 | grep '"ifname":"ipr2mdummy0"'
# a random locally administered address, not the one of every feth
$ip_cmd link show dev ipr2mdummy0 | grep -E 'link/ether [0-9a-f][26ae]:'
! $ip_cmd link show dev ipr2mdummy0 | grep 'link/ether 66:65:74:68' || exit 1
$ip_cmd link set dev ipr2mdummy0 up
$ip_cmd link show dev ipr2mdummy0 | grep -E 'LOWER_UP.* state UP$'
$ip_cmd addr add 192.0.2.211/24 dev ipr2mdummy0
$ip_cmd addr show dev ipr2mdummy0 | grep 'inet 192.0.2.211/24'
$ip_cmd route show | grep 'dev ipr2mdummy0'
$ip_cmd -s link show dev ipr2mdummy0 | grep 'RX:'
! $ip_cmd link add ipr2mdummy0 type dummy || exit 1
$ip_cmd link del ipr2mdummy0
! $ip_cmd link show dev ipr2mdummy0 || exit 1
test "$(ifconfig -l | tr ' ' '\n' | grep -c '^feth' || true)" -eq "$nfeth"

# deleting a dummy by its macOS name deletes its hidden peer too
$ip_cmd link add ipr2mdummy1 type dummy
kdev=$($ip_cmd link show dev ipr2mdummy1 | awk '/altname/ {print $2}')
$ip_cmd link del $kdev
! $ip_cmd link show dev ipr2mdummy1 || exit 1
test "$(ifconfig -l | tr ' ' '\n' | grep -c '^feth' || true)" -eq "$nfeth"

$ip_cmd link add ipr2mveth0 type veth peer name ipr2mveth1
$ip_cmd link set ipr2mveth0 up
$ip_cmd link set ipr2mveth1 up
$ip_cmd link show dev ipr2mveth1 | grep 'LOWER_UP'
$ip_cmd link add link ipr2mveth0 name ipr2mveth0.100 type vlan id 100
$ip_cmd link set dev ipr2mveth0.100 up
$ip_cmd -j link show dev ipr2mveth0.100 | grep '"ifname":"ipr2mveth0.100"'
$ip_cmd link add name ipr2mbr0 type bridge stp_state 0
$ip_cmd link set ipr2mveth1 master ipr2mbr0
$bridge_cmd link show | grep 'ipr2mveth1: .* master ipr2mbr0 '
$ip_cmd link set ipr2mveth1 nomaster
! $bridge_cmd link show | grep 'ipr2mveth1' || exit 1
$ip_cmd link del ipr2mbr0
$ip_cmd link del ipr2mveth0.100
$ip_cmd link del dev ipr2mveth0
! $ip_cmd link show dev ipr2mveth1 || exit 1

# without a peer name, the first free vethN
vpeer=0
while $ip_cmd link show dev veth$vpeer >/dev/null 2>&1; do vpeer=$((vpeer + 1)); done
$ip_cmd link add ipr2mveth2 type veth
$ip_cmd link show dev veth$vpeer
$ip_cmd link del ipr2mveth2
! $ip_cmd link show dev veth$vpeer || exit 1

$ip_cmd link add ipr2mbond0 type bond mode 802.3ad
$ip_cmd link del ipr2mbond0

! $ip_cmd link add link ipr2mnone0 name ipr2mvlan0 type vlan id 100 || exit 1
# a failed add leaves no interface: lo0 cannot have a VLAN
nvlan=$(ifconfig -l | tr ' ' '\n' | grep -c '^vlan' || true)
! $ip_cmd link add link lo0 name ipr2mvlan0 type vlan id 100 || exit 1
! $ip_cmd link show dev ipr2mvlan0 || exit 1
test "$(ifconfig -l | tr ' ' '\n' | grep -c '^vlan' || true)" -eq "$nvlan"

# a new name gets an interface that no other name had, a name given again
# its former interface
$ip_cmd link add ipr2mdumA type dummy
kdevA=$($ip_cmd link show dev ipr2mdumA | awk '/altname/ {print $2}')
$ip_cmd link del ipr2mdumA
$ip_cmd link add ipr2mdumB type dummy
test "$($ip_cmd link show dev ipr2mdumB | awk '/altname/ {print $2}')" != "$kdevA"
$ip_cmd link add ipr2mdumA type dummy
test "$($ip_cmd link show dev ipr2mdumA | awk '/altname/ {print $2}')" = "$kdevA"
$ip_cmd link del ipr2mdumA
$ip_cmd link del ipr2mdumB
# the name of a macOS interface gets that interface
$ip_cmd link add $kdevA type dummy
$ip_cmd link show dev $kdevA | grep -E "^[0-9]+: $kdevA: "
! $ip_cmd link show dev $kdevA | grep altname || exit 1
$ip_cmd link del $kdevA

! $ip_cmd link add ipr2mvrf0 type vrf table 10 || exit 1
! $ip_cmd link add ipr2mtoolongname0 type dummy || exit 1
! $ip_cmd link set dev lo0 name ipr2mlo || exit 1
! $ip_cmd link del ipr2mnone0 || exit 1

## link brief format tests

# Test basic -br link show
$ip_cmd -br link show | grep -E "^lo[0-9]* +[A-Z]+ +"

# Test -br l shorthand
$ip_cmd -br l | grep -E "^lo[0-9]* +[A-Z]+ +"

# Test -br with specific device
$ip_cmd -br link show lo0 | grep -E "^lo0 +[A-Z]+ +"

# Test -br with -j (JSON output should override brief)
$ip_cmd -br -j link show | perl -MJSON -e 'decode_json(<STDIN>)'

# neigh

$ip_cmd nei help 2>&1 >/dev/null | grep "Usage: ip neighbour"

$ip_cmd nei

$ip_cmd nei show

$ip_cmd -c nei show

$ip_cmd -j neigh show | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ip_cmd -j -p neigh show dev lo0 | grep '"dev": "lo0"'

! $ip_cmd neigh asdf || exit 1

## add, replace, change, del, flush

kdevA=$(feth_create)
kdevB=$(feth_create)
sudo ifconfig $kdevA peer $kdevB
sudo ifconfig $kdevA up
sudo ifconfig $kdevB up
$ip_cmd addr add 192.0.2.231/24 dev $kdevA
$ip_cmd -6 addr add 2001:db8:231::1/64 dev $kdevA

$ip_cmd neigh add 192.0.2.232 lladdr 02:00:00:00:02:32 dev $kdevA
hidden=
if $ip_cmd neigh show 192.0.2.232 | grep -q 'lladdr 02:00:00:00:00:00 '; then
	hidden=1
fi
mac() {
	if [ -n "$hidden" ]; then echo 02:00:00:00:00:00; else echo "$1"; fi
}
$ip_cmd neigh show dev $kdevA | grep -x "192.0.2.232 dev $kdevA lladdr $(mac 02:00:00:00:02:32) PERMANENT"
! $ip_cmd neigh add 192.0.2.232 lladdr 02:00:00:00:02:33 dev $kdevA || exit 1
$ip_cmd neigh replace 192.0.2.232 lladdr 02:00:00:00:02:33 dev $kdevA
$ip_cmd neigh show 192.0.2.232 | grep "lladdr $(mac 02:00:00:00:02:33) PERMANENT"
$ip_cmd neigh change 192.0.2.232 lladdr 02:00:00:00:02:32 dev $kdevA nud reachable
$ip_cmd neigh show 192.0.2.232 | grep "lladdr $(mac 02:00:00:00:02:32) REACHABLE"
$ip_cmd neigh del 192.0.2.232 dev $kdevA
! $ip_cmd neigh show dev $kdevA | grep 192.0.2.232 || exit 1
! $ip_cmd neigh del 192.0.2.232 dev $kdevA || exit 1
! $ip_cmd neigh change 192.0.2.232 lladdr 02:00:00:00:02:32 dev $kdevA || exit 1

$ip_cmd -6 neigh add 2001:db8:231::2 lladdr 02:00:00:00:02:34 dev $kdevA
$ip_cmd -6 neigh show dev $kdevA | grep -x "2001:db8:231::2 dev $kdevA lladdr $(mac 02:00:00:00:02:34) PERMANENT"
test "$($ip_cmd -6 neigh show 2001:db8:231::2)" = "2001:db8:231::2 dev $kdevA lladdr $(mac 02:00:00:00:02:34) PERMANENT"
$ip_cmd neigh replace 2001:db8:231::2 lladdr 02:00:00:00:02:35 dev $kdevA
test "$($ip_cmd -6 neigh show 2001:db8:231::2)" = "2001:db8:231::2 dev $kdevA lladdr $(mac 02:00:00:00:02:35) PERMANENT"
$ip_cmd neigh add fe80::2 lladdr 02:00:00:00:02:36 dev $kdevA
$ip_cmd -6 neigh show dev $kdevA | grep -x "fe80::2 dev $kdevA lladdr $(mac 02:00:00:00:02:36) PERMANENT"
$ip_cmd neigh del 2001:db8:231::2 dev $kdevA
$ip_cmd neigh del fe80::2 dev $kdevA
! $ip_cmd -6 neigh show dev $kdevA | grep -E '^(2001:db8:231::2|fe80::2) ' || exit 1

# flush keeps the permanent entries
$ip_cmd neigh add 192.0.2.233 lladdr 02:00:00:00:02:37 dev $kdevA nud reachable
$ip_cmd neigh add 192.0.2.234 lladdr 02:00:00:00:02:38 dev $kdevA
$ip_cmd neigh flush dev $kdevA
! $ip_cmd neigh show dev $kdevA | grep 192.0.2.233 || exit 1
$ip_cmd neigh show dev $kdevA | grep 192.0.2.234
$ip_cmd -6 neigh show dev $kdevA | grep '^2001:db8:231::1 .* PERMANENT'

! $ip_cmd neigh add 192.0.2.235 lladdr 02:00:00:00:02:39 dev $kdevA extern_learn || exit 1
! $ip_cmd neigh add 192.0.2.235 lladdr 02:00:00:00:02:39 dev $kdevA nud noarp || exit 1
! $ip_cmd neigh add 192.0.2.235 lladdr 02:00:00:00:02:39 dev ipr2mnone0 || exit 1
! $ip_cmd neigh show dev $kdevA | grep 192.0.2.235 || exit 1
sudo ifconfig $kdevA destroy
sudo ifconfig $kdevB destroy

# bridge

! $bridge_cmd help || exit 1

$bridge_cmd link help 2>&1 >/dev/null | grep "Usage: bridge link"

$bridge_cmd link

$bridge_cmd link show

$bridge_cmd -c link show

$bridge_cmd -o link show

# ss

$ss_cmd

$ss_cmd -H

$ss_cmd -c

$ss_cmd -j | tee | perl -MJSON -e 'decode_json(<STDIN>)'

$ss_cmd -4

$ss_cmd -6

# IPv6 addresses are printed in full
$ss_cmd -6 -t -a -j | python3 -c '
import ipaddress, json, sys
for s in json.load(sys.stdin):
    for addr in (s["local_addr"], s["peer_addr"]):
        assert addr == "*" or ipaddress.ip_address(addr.split("%")[0]), addr
'

# no kernel control modules, kernel events and the like
$ss_cmd -a -j | python3 -c '
import json, sys
for s in json.load(sys.stdin):
    assert s["netid"] not in ("id", "kevt", "kctl", "vsock"), s
'

$ss_cmd -t

$ss_cmd -u

sudo $ss_cmd -tulpn | grep '^udp'

$ss_cmd -l

$ss_cmd -a

$ss_cmd -s

$ss_cmd -x

$ss_cmd -t -x | grep '^u_'

sudo $ss_cmd -j -p | grep '"netid"'

$ss_cmd -ltpn

$ss_cmd -ltpn sport != :0

$ss_cmd -nat

$ss_cmd --unix

! $ss_cmd asdf || exit 1

! $ss_cmd -t src 192.0.2.1 || exit 1

# tc

$tc_cmd -V
$tc_cmd help 2>&1 >/dev/null | grep "Usage: tc"
$tc_cmd qdisc help 2>&1 >/dev/null | grep "Usage: tc qdisc"

$ip_cmd link add ipr2mdummy2 type dummy
$ip_cmd link set ipr2mdummy2 up
kdev=$($ip_cmd link show dev ipr2mdummy2 | awk '/altname/ {print $2}')
anchor=com.apple/iproute2mac

# a netem, then a tbf under it
$tc_cmd qdisc add dev ipr2mdummy2 root handle 1: netem delay 10000usec loss 1%
$tc_cmd qdisc add dev ipr2mdummy2 parent 1: handle 2 tbf rate 100.0kbit limit 1518 burst 3036
$tc_cmd qdisc show dev ipr2mdummy2 | grep -x 'qdisc netem 1: root delay 10ms loss 1%'
$tc_cmd qdisc show dev ipr2mdummy2 | grep -x 'qdisc tbf 2: parent 1: rate 100Kbit burst 3036b limit 1518b'
$tc_cmd qdisc show | grep 'qdisc netem 1: dev ipr2mdummy2 root'
sudo dnctl list | grep -E '^[0-9]+: +100.000 Kbit/s +10 ms +2048 Bplr 0.010000 '
sudo pfctl -a $anchor -s dummynet 2>/dev/null | grep "dummynet out quick on $kdev all pipe"
sudo pfctl -s info 2>/dev/null | grep 'Status: Enabled'

! $tc_cmd qdisc add dev ipr2mdummy2 root netem delay 20ms || exit 1
# like tc, the handle of a qdisc is its major
$tc_cmd qdisc replace dev ipr2mdummy2 root handle 1:0 netem delay 20ms
$tc_cmd qdisc show dev ipr2mdummy2 | grep -x 'qdisc netem 1: root delay 20ms'
$tc_cmd qdisc show dev ipr2mdummy2 | grep 'qdisc tbf 2: parent 1:'
$tc_cmd qdisc change dev ipr2mdummy2 parent 1: handle 2: tbf rate 1mbit burst 10kb latency 50ms
$tc_cmd qdisc show dev ipr2mdummy2 | grep -x 'qdisc tbf 2: parent 1: rate 1Mbit burst 10240b lat 50ms'
$tc_cmd qdisc change dev ipr2mdummy2 root netem loss 100%
$tc_cmd qdisc show dev ipr2mdummy2 | grep -x 'qdisc netem 1: root loss 100%'
! $tc_cmd qdisc replace dev ipr2mdummy2 parent 1: netem delay 30ms || exit 1
$tc_cmd qdisc replace dev ipr2mdummy2 root tbf rate 1mbit burst 10kb limit 10kb
test "$($tc_cmd qdisc show dev ipr2mdummy2)" = "qdisc tbf 1: root rate 1Mbit burst 10240b limit 10240b"

$tc_cmd qdisc del dev ipr2mdummy2 root
test -z "$($tc_cmd qdisc show dev ipr2mdummy2)"
! sudo pfctl -a $anchor -s dummynet 2>/dev/null | grep "on $kdev " || exit 1
! $tc_cmd qdisc del dev ipr2mdummy2 root || exit 1

# what dummynet does not do
! $tc_cmd qdisc add dev ipr2mdummy2 root netem delay 10ms 2ms 25% || exit 1
! $tc_cmd qdisc add dev ipr2mdummy2 root netem delay 1500usec || exit 1
! $tc_cmd qdisc add dev ipr2mdummy2 root netem duplicate 1% || exit 1
! $tc_cmd qdisc add dev ipr2mdummy2 root handle 1: prio || exit 1
! $tc_cmd filter add dev ipr2mdummy2 parent 1: protocol ip u32 match ip dst 192.0.2.1/32 flowid 1:1 || exit 1
! $tc_cmd qdisc add dev ipr2mnone0 root netem delay 10ms || exit 1
test -z "$($tc_cmd qdisc show dev ipr2mdummy2)"
$ip_cmd link del ipr2mdummy2

echo "Tests passed!!"
