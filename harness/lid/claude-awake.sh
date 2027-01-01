#!/bin/sh
# Root helper for a closed lid (docs/specs/keep-awake-lid.md). launchd runs it at boot, when the heartbeat file changes
# and every 30 s. It is the only thing that turns sleep off, and it may do two things as root:
# `pmset -a disablesleep 0|1` and `pmset sleepnow`.
# It takes no arguments. From the user it reads only whether the heartbeat is a plain file and when it changed.
# Any program that runs as that user can keep the heartbeat fresh, within the limits below.
# In the state folder: `user` the heartbeat's path, `held` our record that sleep is off by us, `since` and `battery`
# the two clocks, `stop` (written by install.sh and uninstall.sh) no hold.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022
FRESH=660          # seconds a heartbeat counts
FLOOR=30           # percent of battery under which sleep is on
ON_BATTERY=7200    # seconds of hold on battery with the lid shut
AT_MOST=43200      # seconds of hold in all with the lid shut
HOT=2              # thermal pressure level that releases
WAIT=10            # seconds a tool may take

TOP=
PMSET=/usr/bin/pmset
IOREG=/usr/sbin/ioreg
NOTIFY=/usr/bin/notifyutil
SYSCTL=/usr/sbin/sysctl
DATE=/bin/date
STAT=/usr/bin/stat
# Stand-ins for tests. Never as root.
if [ -n "${CLAUDE_LID_FAKES:-}" ] && [ "$(/usr/bin/id -u)" != 0 ]; then
    F=$CLAUDE_LID_FAKES
    TOP=$F/root PMSET=$F/pmset IOREG=$F/ioreg NOTIFY=$F/notifyutil SYSCTL=$F/sysctl DATE=$F/date STAT=$F/stat WAIT=3
fi
S=$TOP/var/db/claude-awake
[ -d "$S" ] || exit 0

# A hung tool is cut off. launchd starts no new run while one is still going.
run() { /usr/bin/perl -e 'alarm shift; exec @ARGV' $WAIT "$@"; }

# Told to end part way: sleep goes on, and the record stays so that a later run finishes.
ended() {
    [ ! -e "$S/held" ] || run $PMSET -a disablesleep 0 >/dev/null
    exit 1
}
trap ended TERM INT HUP

# The lid. Fails when it cannot be told. `sleeps` means it is shut and closing it would sleep the Mac.
read_lid() {
    shut= sleeps=
    lid=$(run $IOREG -r -k AppleClamshellState -d 1) || return 1
    case $lid in
        *'"AppleClamshellState" = Yes'*)
            shut=1
            case $lid in *'"AppleClamshellCausesSleep" = Yes'*) sleeps=1 ;; esac ;;
        *'"AppleClamshellState" = No'*) ;;
        *) return 1 ;;
    esac
}

# Turn sleep on again. Only ever undoes our own setting. The record stays until all of it is done.
release() {
    [ -e "$S/held" ] || return 0
    run $PMSET -a disablesleep 0 >/dev/null || exit 1
    read_lid || exit 1
    [ -z "$sleeps" ] || run $PMSET sleepnow >/dev/null || exit 1
    /bin/rm -f "$S/held"
}

# Is the heartbeat fresh? Anything that cannot be read counts as no.
beat=$(/bin/cat "$S/user" 2>/dev/null)
now=$(run $DATE +%s)
boot=$(run $SYSCTL -n kern.boottime 2>/dev/null | /usr/bin/sed -n 's/^{ sec = \([0-9]*\),.*/\1/p')
want=
at=
look=$(run $STAT -f '%HT %m' "$beat" 2>/dev/null)   # one look, which follows no link
case $look in "Regular File "*) at=${look##* } ;; esac
if [ -n "$now" ] && [ -n "$boot" ] && [ -n "$at" ]; then
    [ $((now - at)) -le $FRESH ] && [ $((at - now)) -le 60 ] && [ "$at" -ge "$boot" ] && want=1
fi
[ ! -e "$S/stop" ] || want=

# An open lid starts the clocks over. A stale heartbeat does not.
if read_lid; then
    [ -n "$shut" ] || /bin/rm -f "$S/since" "$S/battery"
else
    want=
fi

on_battery=
power=$(run $PMSET -g batt 2>/dev/null)
case $power in
    *"'Battery Power'"*)
        on_battery=1
        percent=$(printf '%s\n' "$power" | /usr/bin/sed -n 's/.*[^0-9]\([0-9]\{1,3\}\)%.*/\1/p')
        { [ -n "$percent" ] && [ "$percent" -ge $FLOOR ]; } || want= ;;
    *"'AC Power'"*)
        /bin/rm -f "$S/battery" ;;
    *)  # no reading is fine only on a Mac without a battery
        smart=$(run $IOREG -r -c AppleSmartBattery) || want=
        [ -z "$smart" ] || want= ;;
esac
heat=$(run $NOTIFY -g com.apple.system.thermalpressurelevel 2>/dev/null)
heat=${heat##* }
case $heat in
    [0-9]) [ "$heat" -lt $HOT ] || want= ;;
    *) want= ;;
esac

# Has the clock in file $1 reached $2 seconds? No clock has not, and one from before boot is removed.
# One that cannot be read or is in the future has.
over() {
    [ -e "$1" ] || [ -L "$1" ] || return 1
    start=$(/bin/cat "$1" 2>/dev/null)
    case $start in ''|0*|*[!0-9]*) return 0 ;; esac
    [ "$start" -ge "$boot" ] || { /bin/rm -f "$1"; return 1; }
    [ "$start" -gt "$now" ] || [ $((now - start)) -ge $2 ]
}
if [ -n "$want" ]; then
    if over "$S/since" $AT_MOST || { [ -n "$on_battery" ] && over "$S/battery" $ON_BATTERY; }; then
        want=
    fi
fi

if [ -n "$want" ]; then
    live=$(run $PMSET -g live 2>/dev/null) || live=
    off=$(printf '%s\n' "$live" | /usr/bin/awk '$1 == "SleepDisabled" { print $2 }')
    if [ -n "$sleeps" ] && [ -n "$on_battery" ]; then
        # on battery with the lid shut, a hold only goes on: it may be in a bag
        { [ -e "$S/held" ] && [ "$off" = 1 ]; } || want=
    elif [ ! -e "$S/held" ]; then
        # unreadable, or off by the user's own setting: leave it
        { [ -n "$live" ] && [ "$off" != 1 ]; } || want=
    fi
fi

if [ -n "$want" ]; then
    : > "$S/held" || exit 1   # the record comes before the change
    if [ -n "$shut" ]; then   # the clocks start only with the lid shut
        [ -f "$S/since" ] || echo "$now" > "$S/since"
        [ -z "$on_battery" ] || [ -f "$S/battery" ] || echo "$now" > "$S/battery"
    fi
    [ "$off" = 1 ] || run $PMSET -a disablesleep 1 >/dev/null || exit 1
    [ ! -e "$S/stop" ] || release   # an install or uninstall began meanwhile
else
    release
fi
exit 0
