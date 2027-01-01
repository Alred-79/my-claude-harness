#!/bin/sh
# Run: sudo /bin/sh uninstall.sh
# Unloads the root LaunchDaemon and removes what install.sh wrote. If the helper had turned sleep off, it turns it on
# again (`pmset -a disablesleep 0`). A setting you made yourself is left alone, and one that install.sh changed is not
# set back. Safe to stop at any point and to run again.
set -eu
PATH=/usr/bin:/bin:/usr/sbin:/sbin

TOP=
ID=/usr/bin/id
PMSET=/usr/bin/pmset
LAUNCHCTL=/bin/launchctl
TRIES=30
# Stand-ins for tests. Never as root.
if [ -n "${CLAUDE_LID_FAKES:-}" ] && [ "$(/usr/bin/id -u)" != 0 ]; then
    F=$CLAUDE_LID_FAKES
    TOP=$F/root ID=$F/id PMSET=$F/pmset LAUNCHCTL=$F/launchctl TRIES=5
fi

[ "$($ID -u)" = 0 ] || { echo "Run it with sudo." >&2; exit 1; }
S=$TOP/var/db/claude-awake
helper=$TOP/Library/PrivilegedHelperTools/local.claude-awake
plist=$TOP/Library/LaunchDaemons/local.claude-awake.plist

keep() { echo "$1, so the files are kept. Run this again." >&2; exit 1; }
# Turn sleep on if our record says the helper turned it off. The record stays until the end.
normal_sleep() {
    [ -e "$S/held" ] || return 0
    $PMSET -a disablesleep 0 || keep "pmset failed"
    live=$($PMSET -g live) || keep "pmset failed"
    off=$(printf '%s\n' "$live" | /usr/bin/awk '$1 == "SleepDisabled" { print $2 }')
    [ "$off" != 1 ] || keep "Sleep is still off"
}

if [ -d "$S" ]; then : > "$S/stop"; fi   # from here the helper holds nothing
[ ! -e "$S/held" ] || echo "Turning sleep on again (pmset -a disablesleep 0)."
normal_sleep
$LAUNCHCTL bootout system/local.claude-awake 2>/dev/null || :
# A run still in flight could turn sleep off after this script turned it on.
n=0
while $LAUNCHCTL print system/local.claude-awake >/dev/null 2>&1; do
    n=$((n + 1))
    [ $n -lt $TRIES ] || keep "The helper did not stop"
    /bin/sleep 1
done
normal_sleep
if [ -f "$S/user" ]; then /bin/rm -f "$(/bin/cat "$S/user")" || :; fi
/bin/rm -f "$plist" "$plist.new" "$helper" "$helper.new"
normal_sleep
/bin/rm -f "$S/user" "$S/user.new" "$S/held" "$S/since" "$S/battery" "$S/stop"
if [ -d "$S" ]; then /bin/rmdir "$S"; fi
echo "Removed."
