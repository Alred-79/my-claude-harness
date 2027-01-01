#!/bin/sh
# Run: sudo /bin/sh install.sh      Undo: sudo /bin/sh uninstall.sh
# Read this folder first. It permits a root LaunchDaemon that turns sleep off and on (`pmset disablesleep`, `sleepnow`)
# while your heartbeat file is fresh. Any program that runs as you can keep it fresh, within the helper's limits
# (battery 30 percent, 2 hours on battery and 12 hours in all with the lid shut, heat). It adds no sudoers rule.
# It sets normal sleep (`pmset -a disablesleep 0`), also if you had turned sleep off yourself.
# Safe to stop at any point and to run again: sleep is turned on before anything else changes, and the helper holds
# nothing while the file `stop` is there, which is removed last.
set -eu
PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022

TOP=
ID=/usr/bin/id
PMSET=/usr/bin/pmset
LAUNCHCTL=/bin/launchctl
CHOWN=/usr/sbin/chown
TRIES=30
# Stand-ins for tests. Never as root.
if [ -n "${CLAUDE_LID_FAKES:-}" ] && [ "$(/usr/bin/id -u)" != 0 ]; then
    F=$CLAUDE_LID_FAKES
    TOP=$F/root ID=$F/id PMSET=$F/pmset LAUNCHCTL=$F/launchctl CHOWN=$F/chown TRIES=5
fi

die() { echo "Not installed: $1" >&2; exit 1; }
[ "$($ID -u)" = 0 ] || die "run it with sudo."
user=${SUDO_USER:-}
[ -n "$user" ] && [ "$user" != root ] || die "run it with sudo from your own account."
home=$($ID -P "$user" | /usr/bin/cut -d: -f9)
case $home in /*) ;; *) die "no home folder found." ;; esac
case $home in *[!A-Za-z0-9/._+-]*) die "the home folder's path has an unexpected character." ;; esac

here=$(/usr/bin/dirname "$0")
helper=$TOP/Library/PrivilegedHelperTools/local.claude-awake
plist=$TOP/Library/LaunchDaemons/local.claude-awake.plist
S=$TOP/var/db/claude-awake
heartbeat=$home/.claude-awake-heartbeat

read_off() {
    live=$($PMSET -g live) || die "pmset failed."
    off=$(printf '%s\n' "$live" | /usr/bin/awk '$1 == "SleepDisabled" { print $2 }')
}
normal_sleep() {
    $PMSET -a disablesleep 0 || die "pmset failed."
    read_off
    [ "$off" != 1 ] || die "sleep is still off. Run this again."
}
# Put what was written to $1.new in place as $1, root's, with mode $2.
place() {
    $CHOWN root:wheel "$1.new"
    /bin/chmod "$2" "$1.new"
    /bin/mv -f "$1.new" "$1"
}

read_off
echo "SleepDisabled is ${off:-not listed} now. This sets it to 0, normal sleep (pmset -a disablesleep 0),"
echo "also if you set it yourself. uninstall.sh does not set it back. If this stops part way, run it again."
for file in claude-awake.sh local.claude-awake.plist; do
    [ -r "$here/$file" ] || die "$file is not next to this script."
done

/bin/mkdir -p "$S"
$CHOWN root:wheel "$S"
/bin/chmod 755 "$S"
: > "$S/stop"   # from here the helper holds nothing
normal_sleep
trap 'exit 1' HUP INT TERM
trap '$PMSET -a disablesleep 0 || :' EXIT

$LAUNCHCTL bootout system/local.claude-awake 2>/dev/null || :
# A run still in flight could turn sleep off after this script turned it on.
n=0
while $LAUNCHCTL print system/local.claude-awake >/dev/null 2>&1; do
    n=$((n + 1))
    [ $n -lt $TRIES ] || die "the old helper did not stop."
    /bin/sleep 1
done
/bin/rm -f "$S/held" "$S/since" "$S/battery"

/bin/mkdir -p "${helper%/*}" "${plist%/*}"
/bin/cp "$here/claude-awake.sh" "$helper.new"
place "$helper" 755
printf '%s\n' "$heartbeat" > "$S/user.new"
place "$S/user" 644
/usr/bin/sed "s|@HEARTBEAT@|$heartbeat|" "$here/local.claude-awake.plist" > "$plist.new"
place "$plist" 644   # last: launchd loads it at boot, so the helper is there by then
normal_sleep
$LAUNCHCTL bootstrap system "$plist" || { /bin/rm -f "$helper" "$plist"; die "launchd did not load it."; }
trap - EXIT
echo "Installed. A closed lid now stays awake while harness jobs run."
/bin/rm -f "$S/stop"
