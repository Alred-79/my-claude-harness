#!/usr/bin/env python3
"""A closed lid (docs/specs/keep-awake-lid.md, R10 to R15): the heartbeat, the root helper, its install and uninstall.
pmset, ioreg, the thermal level, boot time, the clock, launchd, id and chown are stand-ins, so nothing here needs root
or changes a power setting."""
import os, shutil, signal, subprocess, time, unittest

from tests import HERE, agentview
from test_awake import Case, BATTERY, MAINS
import awake

LID = os.path.join(os.path.dirname(HERE), 'lid')
FAKES = {
    'pmset': '''case "$1 $2" in
  "-g batt") echo look >> "AT/looks"; cat "AT/power" ;;
  "-g live"|"-g ") [ -e "AT/nosettings" ] && exit 1; printf ' SleepDisabled\\t\\t%s\\n' "$(cat "AT/off")" ;;
  "-g assertions") ;;
  "-a disablesleep") [ -e "AT/failset" ] && exit 1; [ -e "AT/stick" ] || echo "$3" > "AT/off"
    if [ "$3" = 1 ] && [ -e "AT/stopnow" ]; then : > "AT/root/var/db/claude-awake/stop"; fi ;;
  "sleepnow ") if [ -e "AT/failnow" ]; then exit 1; fi ;;
esac''',
    'stat': 'exec /usr/bin/stat "$@"',
    'ioreg': '[ -e "AT/failioreg" ] && exit 1; case "$*" in *AppleSmartBattery*) cat "AT/smart" ;; *) cat "AT/clamshell" ;; esac',
    'notifyutil': 'echo "com.apple.system.thermalpressurelevel $(cat "AT/thermal")"',
    'sysctl': 'echo "{ sec = $(cat "AT/boot"), usec = 0 } Thu"',
    'date': 'cat "AT/now"',
    # `loaded` is launchd's state. `running` is how many more times `print` still finds a daemon that was booted out.
    'launchctl': '''case $1 in
  print) n=$(cat "AT/running" 2>/dev/null) || n=0; if [ "$n" -gt 0 ]; then echo $((n - 1)) > "AT/running"; else [ -e "AT/loaded" ]; fi ;;
  bootstrap) [ ! -e "AT/failboot" ] && [ ! -e "AT/loaded" ] && : > "AT/loaded" ;;
  bootout) rm -f "AT/loaded" ;;
esac''',
    'id': '''case "$1" in -u) echo 0 ;; -P) echo "u:*:501:20::0:0:U:AT/home:/bin/zsh" ;; esac''',
    'chown': ':',
}
SHUT = '  "AppleClamshellState" = Yes\n  "AppleClamshellCausesSleep" = Yes\n'
OPEN = '  "AppleClamshellState" = No\n  "AppleClamshellCausesSleep" = Yes\n'


class Lid(Case):
    install = True

    def setUp(self):
        super().setUp()
        for name, body in FAKES.items():
            log = '' if name in ('date', 'sysctl', 'id') else f'echo "{name} $*" >> "AT/log"\n'
            os.chmod(self.put(self.path(name), ('#!/bin/sh\n' + log + body + '\n').replace('AT', self.at)), 0o755)
        os.environ['CLAUDE_LID_FAKES'] = self.at   # Case's patch.dict puts the environment back
        os.environ['SUDO_USER'] = 'u'
        self.start = int(time.time())
        for name, text in (('off', '0'), ('smart', 'battery'), ('clamshell', OPEN), ('thermal', '0'),
                           ('boot', str(self.start - 86400)), ('now', str(self.start))):
            self.say(name, text)
        os.makedirs(self.path('home'))
        self.helper_path = self.path('root', 'Library', 'PrivilegedHelperTools', 'local.claude-awake')
        self.beat_path = self.path('home', '.claude-awake-heartbeat')
        self.held = self.path('root', 'var', 'db', 'claude-awake', 'held')
        if self.install:
            self.run_script(os.path.join(LID, 'install.sh'))
            self.forget_log()

    def path(self, *parts):
        return os.path.join(self.at, *parts)

    def say(self, name, text):
        self.put(self.path(name), text)

    def run_script(self, script, *args, code=0):
        done = subprocess.run(['/bin/sh', script, *args], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def helper(self, later=0, **more):
        """One run of the installed helper, `later` seconds from the start."""
        self.say('now', str(self.start + later if later else int(time.time())))
        self.run_script(self.helper_path, **more)

    def beat(self, later=0, age=0):
        """A heartbeat written `age` seconds before the helper run that follows it."""
        self.put(self.beat_path, '')
        os.utime(self.beat_path, (self.start + later - age,) * 2)
        self.helper(later)

    def state_file(self, name):
        return os.path.join(os.path.dirname(self.held), name)

    def shut_while_held(self, later=1):
        """A hold that began with the lid open, then the lid closed."""
        self.say('clamshell', OPEN)
        self.beat(later)
        self.say('clamshell', SHUT)
        self.beat(later)

    def off(self):
        with open(self.path('off')) as f:
            return f.read().strip()

    def log(self):
        try:
            with open(self.path('log')) as f:
                return f.read()
        except OSError:
            return ''

    def forget_log(self):
        self.say('log', '')

    def nothing_live(self):
        self.die(900001)
        awake.check()

    def assertBeat(self, there):
        self.assertEqual(os.path.isfile(self.beat_path), there)

    def assertNormal(self):
        self.assertEqual((self.off(), os.path.exists(self.held)), ('0', False))

    def unbeat(self):
        if os.path.isdir(self.beat_path) and not os.path.islink(self.beat_path):
            shutil.rmtree(self.beat_path)
        elif os.path.lexists(self.beat_path):
            os.remove(self.beat_path)

    def snapshot(self):
        """The machine as it is: the root's files, the sleep setting and launchd's state."""
        keep = self.path('keep', str(time.monotonic_ns()))
        shutil.copytree(self.path('root'), os.path.join(keep, 'root'))
        return keep, self.off(), os.path.exists(self.path('loaded'))

    def restore(self, snapshot):
        keep, off, loaded = snapshot
        shutil.rmtree(self.path('root'))
        shutil.copytree(os.path.join(keep, 'root'), self.path('root'))
        self.say('off', off)
        self.say('boot', str(self.start - 86400))
        self.say('now', str(self.start))
        if loaded:
            self.say('loaded', '')
        elif os.path.exists(self.path('loaded')):
            os.remove(self.path('loaded'))

    def launchd(self):
        """launchd starting the daemon, if it has it loaded."""
        if os.path.exists(self.path('loaded')):
            subprocess.run(['/bin/sh', self.helper_path], capture_output=True, timeout=30)

    def cuts(self, script, sig):
        """Copies of `script`, each with `kill -<sig> $$` after one more of its lines, wherever sh still reads it."""
        with open(script) as f:
            lines = f.read().split('\n')
        for name in ('claude-awake.sh', 'local.claude-awake.plist'):
            os.makedirs(self.path('cut'), exist_ok=True)
            shutil.copy(os.path.join(LID, name), self.path('cut', name))
        copy = self.path('cut', 'cut-' + os.path.basename(script))
        found = 0
        for n in range(1, len(lines)):
            line = lines[n - 1].strip()
            if not line or line.startswith('#') or line.endswith(('\\', '|', '&&')):
                continue
            self.put(copy, '\n'.join(lines[:n] + [f'kill -{sig} $$'] + lines[n:]))
            if subprocess.run(['/bin/sh', '-n', copy], capture_output=True).returncode == 0:
                found += 1
                yield n, copy
        self.assertGreater(found, 10)


class Helper(Lid):
    def test_r10_heartbeat_turns_sleep_off_and_on(self):
        """The real path: the hook's look, then the installed helper."""
        self.agent()
        awake.check()
        self.helper()
        self.assertEqual(self.off(), '1')
        self.nothing_live()
        self.helper()
        self.assertEqual(self.off(), '0')
        self.assertNotIn('sleepnow', self.log())

    def test_r10_a_closed_lid_is_sent_to_sleep_after_release(self):
        self.beat()
        self.say('clamshell', SHUT)
        os.remove(self.beat_path)
        self.helper()
        self.assertIn('pmset -a disablesleep 0\n', self.log())
        self.assertIn('pmset sleepnow', self.log())

    def test_r11_the_users_own_setting_is_left_alone_and_named(self):
        self.say('off', '1')
        self.beat()
        os.remove(self.beat_path)
        self.helper()
        self.assertEqual((self.off(), os.path.exists(self.held)), ('1', False))
        self.assertNotIn('disablesleep', self.log())
        self.assertEqual(awake.lid_line(), 'Sleep is off by your own setting.')
        self.assertIn('Sleep is off by your own setting.', agentview.screen(
            state=self.state, projects=os.path.join(self.cfg, 'projects')))

    def test_r11_unreadable_settings_change_nothing_and_the_record_comes_first(self):
        self.say('nosettings', '')
        self.beat()
        self.assertNotIn('disablesleep', self.log())
        os.remove(self.path('nosettings'))
        self.say('failset', '')
        self.put(self.beat_path, '')
        self.say('now', str(int(time.time())))
        self.run_script(self.helper_path, code=1)
        self.assertTrue(os.path.isfile(self.held))

    def test_r12_a_heartbeat_that_says_nothing_new_releases(self):
        for name, spoil in (('missing', lambda: os.remove(self.beat_path)),
                            ('old', lambda: os.utime(self.beat_path, (time.time() - 700,) * 2)),
                            ('before boot', lambda: self.say('boot', str(int(time.time()) + 30))),
                            ('a link', lambda: (os.rename(self.beat_path, self.path('real')),
                                                os.symlink(self.path('real'), self.beat_path)))):
            with self.subTest(name):
                self.say('boot', str(self.start - 86400))
                if os.path.lexists(self.beat_path):
                    os.remove(self.beat_path)
                self.beat()
                self.assertEqual(self.off(), '1')
                spoil()
                self.helper()
                self.assertEqual((self.off(), os.path.exists(self.held)), ('0', False))

    def test_r12_a_run_that_fails_part_way_is_finished_by_the_next(self):
        self.beat()
        self.say('clamshell', SHUT)
        os.remove(self.beat_path)
        for broken in ('failset', 'failnow'):
            self.say(broken, '')
            self.run_script(self.helper_path, code=1)
            self.assertTrue(os.path.isfile(self.held))
            os.remove(self.path(broken))
        self.forget_log()
        self.helper()
        self.assertEqual((self.off(), os.path.exists(self.held)), ('0', False))
        self.assertIn('pmset sleepnow', self.log())

    def test_r13_low_or_unreadable_battery_and_heat_release(self):
        for name, file, text, off in (('30 percent', 'power', BATTERY.format(30), '1'),
                                      ('29 percent', 'power', BATTERY.format(29), '0'),
                                      ('no percent', 'power', "Now drawing from 'Battery Power'\n", '0'),
                                      ('a battery, no reading', 'power', '', '0'),
                                      ('no battery at all', 'smart', '', '1'),
                                      ('warm', 'thermal', '1', '1'),
                                      ('hot', 'thermal', '2', '0'),
                                      ('no thermal reading', 'thermal', '', '0')):
            with self.subTest(name):
                self.power(MAINS.format(80))
                self.say('smart', 'battery')
                self.say('thermal', '0')
                self.beat()
                self.assertEqual(self.off(), '1')
                if name == 'no battery at all':
                    self.power('')
                self.say(file, text)
                self.beat()
                self.assertEqual(self.off(), off)

    def test_r13_two_hours_on_battery_and_twelve_hours_in_all(self):
        for name, power, limit in (('battery', BATTERY, 7200), ('mains', MAINS, 43200)):
            with self.subTest(name):
                self.power(power.format(80))
                self.shut_while_held()
                self.beat(limit - 60)
                self.assertEqual(self.off(), '1')
                self.beat(limit + 1)
                self.assertEqual(self.off(), '0')
                self.beat(limit + 60)
                self.assertEqual(self.off(), '0')   # stays on while the same heartbeat goes on
                os.remove(self.beat_path)
                self.helper(limit + 90)
                self.say('clamshell', OPEN)
                self.beat(limit + 120)
                self.assertEqual(self.off(), '1')
                os.remove(self.beat_path)
                self.helper(limit + 150)

    def test_r13_time_on_mains_does_not_count_as_battery_time(self):
        self.power(BATTERY.format(80))
        self.shut_while_held()
        self.power(MAINS.format(80))
        self.beat(7000)
        self.power(BATTERY.format(80))
        self.beat(7300)
        self.assertEqual(self.off(), '1')

    def test_r10_no_hold_starts_with_the_lid_already_shut(self):
        self.say('clamshell', SHUT)
        self.beat()
        self.assertEqual((self.off(), os.path.exists(self.held)), ('0', False))
        self.assertNotIn('disablesleep', self.log())

    def test_r13_the_sleep_after_a_limit_does_not_buy_a_new_hold(self):
        self.power(BATTERY.format(80))
        self.shut_while_held()
        self.beat(7300)
        self.assertEqual(self.off(), '0')
        os.remove(self.beat_path)   # the Mac slept, so the heartbeat went stale
        self.helper(9000)
        self.beat(9030)
        self.assertEqual(self.off(), '0')

    def test_r13_the_clocks_do_not_run_with_the_lid_open(self):
        self.power(BATTERY.format(80))
        self.beat(1)
        self.beat(50000)
        self.assertEqual(self.off(), '1')

    def test_r13_opening_the_lid_starts_the_limits_over(self):
        self.power(BATTERY.format(80))
        self.shut_while_held()
        self.beat(7300)
        self.assertEqual(self.off(), '0')
        self.say('clamshell', OPEN)
        self.beat(7330)
        self.assertEqual(self.off(), '1')
        self.say('clamshell', SHUT)
        self.beat(7360)
        self.beat(14000)   # under 2 hours since the lid closed again
        self.assertEqual(self.off(), '1')

    def test_r12_a_hung_tool_is_cut_short(self):
        self.beat()
        self.put(self.path('notifyutil'), '#!/bin/sh\nexec sleep 20\n')
        began = time.time()
        self.helper()
        self.assertLess(time.time() - began, 15)
        self.assertEqual(self.off(), '0')

    def test_r12_a_link_swapped_in_during_the_look_counts_as_no(self):
        self.put(self.path('stat'), ('#!/bin/sh\nfor last; do :; done\nmv "$last" "AT/real"; ln -s "AT/real" "$last"\n'
                                     'exec /usr/bin/stat "$@"\n').replace('AT', self.at))
        self.beat()
        self.assertTrue(os.path.islink(self.beat_path))
        self.assertEqual(self.off(), '0')

    def test_r13_a_clock_that_cannot_be_read_counts_as_run_out(self):
        for name, clock, text in (('empty since', 'since', ''), ('words in since', 'since', 'soon'),
                                  ('empty battery', 'battery', ''), ('half a number', 'battery', '12x')):
            with self.subTest(name):
                self.power(BATTERY.format(80))
                self.shut_while_held()
                self.assertEqual(self.off(), '1')
                self.put(self.state_file(clock), text)
                self.beat(60)
                self.assertEqual(self.off(), '0')
                os.remove(self.beat_path)
                self.helper(90)

    def test_r10_a_closed_lid_holds_while_the_heartbeat_is_fresh(self):
        self.power(MAINS.format(80))
        self.say('clamshell', SHUT)
        self.beat()
        self.assertEqual((self.off(), os.path.exists(self.held)), ('1', True))
        self.unbeat()
        self.helper()
        self.assertNormal()
        self.assertIn('pmset sleepnow', self.log())

    def test_r10_r17_with_the_lid_shut_a_hold_starts_on_mains_only(self):
        self.say('clamshell', SHUT)
        self.beat()   # on battery
        self.assertNormal()
        self.assertNotIn('disablesleep', self.log())
        self.power(MAINS.format(80))   # the charger comes back and work resumes
        self.beat()
        self.assertEqual(self.off(), '1')
        self.power(BATTERY.format(80))   # pulled again: the running hold goes on
        self.beat()
        self.assertEqual(self.off(), '1')
        self.say('off', '0')   # something turned sleep on: on battery it stays on
        self.beat()
        self.assertNormal()
        self.power('')   # a Mac without a battery
        self.say('smart', '')
        self.beat()
        self.assertEqual(self.off(), '1')

    def test_r12_every_way_of_losing_the_heartbeat_ends_in_normal_sleep(self):
        def reboot():
            self.say('boot', str(self.start + 30))
            return 60

        def logout():   # the home folder is gone from view
            os.rename(self.path('home'), self.path('away'))
            return 60

        def battery_fails():
            self.power('')
            return 0

        for name, lose in (('harness killed', lambda: 661), ('reboot', reboot), ('logout', logout),
                           ('battery reading fails', battery_fails),
                           ('old', lambda: os.utime(self.beat_path, (self.start - 700,) * 2) or 0),
                           ('future', lambda: os.utime(self.beat_path, (self.start + 3600,) * 2) or 0),
                           ('link', lambda: os.rename(self.beat_path, self.path('real'))
                            or os.symlink(self.path('real'), self.beat_path) or 0),
                           ('folder', lambda: os.remove(self.beat_path) or os.mkdir(self.beat_path) or 0)):
            with self.subTest(name):
                if os.path.isdir(self.path('away')):
                    os.rename(self.path('away'), self.path('home'))
                self.unbeat()
                self.say('boot', str(self.start - 86400))
                self.power(MAINS.format(80))
                self.say('clamshell', SHUT)
                self.beat()
                self.assertEqual(self.off(), '1')
                self.helper(lose())
                self.assertNormal()

    def test_r12_a_helper_killed_at_any_step_is_finished_by_the_next_run(self):
        self.power(MAINS.format(80))
        self.say('clamshell', SHUT)
        self.put(self.beat_path, '')
        os.utime(self.beat_path, (self.start,) * 2)
        starting = self.snapshot()
        self.helper()
        self.assertEqual(self.off(), '1')
        releasing = self.snapshot()
        for name, state, beating in (('starting', starting, True), ('releasing', releasing, False)):
            for sig in ('KILL', 'TERM'):
                for n, copy in self.cuts(os.path.join(LID, 'claude-awake.sh'), sig):
                    with self.subTest(f'{name}, {sig} after line {n}'):
                        self.restore(state)
                        self.unbeat()
                        if beating:
                            self.put(self.beat_path, '')
                            os.utime(self.beat_path, (self.start,) * 2)
                        subprocess.run(['/bin/sh', copy], capture_output=True, timeout=30)
                        self.unbeat()
                        self.launchd()
                        self.assertNormal()

    def test_r12_a_signal_during_a_run_turns_sleep_on(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig.name):
                if os.path.exists(self.path('in')):
                    os.remove(self.path('in'))
                self.put(self.path('notifyutil'), '#!/bin/sh\necho "x 0"\n')
                self.beat()
                self.assertEqual(self.off(), '1')
                self.put(self.path('notifyutil'),
                         f'#!/bin/sh\n: > "{self.path("in")}"\n/bin/sleep 1\necho "x 0"\n')
                run = subprocess.Popen(['/bin/sh', self.helper_path])
                while not os.path.exists(self.path('in')):
                    time.sleep(0.02)
                run.send_signal(sig)
                self.assertNotEqual(run.wait(timeout=30), 0)
                self.assertEqual((self.off(), os.path.exists(self.held)), ('0', True))

    def test_r13_a_run_out_clock_outlasts_a_stale_heartbeat(self):
        self.power(MAINS.format(80))
        self.shut_while_held()
        self.beat(43201)
        self.assertEqual(self.off(), '0')
        self.unbeat()   # the Mac slept
        self.helper(45000)
        self.assertTrue(os.path.isfile(self.state_file('since')))
        self.beat(45030)
        self.assertNormal()

    def test_r13_a_clock_from_before_boot_starts_over_and_one_from_the_future_has_run_out(self):
        for name, value, off in (('before boot', self.start - 90000, '1'), ('future', self.start + 5000, '0')):
            with self.subTest(name):
                self.shut_while_held()
                self.assertEqual(self.off(), '1')
                self.put(self.state_file('since'), f'{value}\n')
                self.beat(60)
                self.assertEqual(self.off(), off)

    def test_r13_a_lid_that_ioreg_does_not_name_turns_sleep_on(self):
        self.beat()
        self.say('clamshell', '')
        self.put(self.beat_path, '')
        self.say('now', str(int(time.time())))
        self.run_script(self.helper_path, code=1)
        self.assertEqual((self.off(), os.path.exists(self.held)), ('0', True))

    def test_r14_a_stop_file_releases_and_no_hold_starts(self):
        self.beat()
        self.put(self.state_file('stop'), '')
        self.beat()
        self.assertNormal()
        self.forget_log()
        self.beat()
        self.assertNotIn('disablesleep', self.log())

    def test_r14_a_stop_written_while_sleep_is_turned_off_releases_at_once(self):
        self.say('stopnow', '')
        self.beat()
        self.assertIn('pmset -a disablesleep 1\n', self.log())
        self.assertNormal()

    def test_r11_r14_install_says_what_it_changes(self):
        self.say('off', '1')
        out = self.run_script(os.path.join(LID, 'install.sh'))
        self.assertIn('SleepDisabled is 1', out)
        self.assertIn('also if you set it yourself', out)
        self.assertIn('does not set it back', out)

    def interrupted(self, name, check):
        """`name` cut at every line, from a running hold. Afterwards sleep is on, or a loaded helper will turn it on."""
        self.shut_while_held()
        self.assertEqual(self.off(), '1')
        running = self.snapshot()
        for sig in ('KILL', 'TERM'):
            for n, copy in self.cuts(os.path.join(LID, name), sig):
                with self.subTest(f'{sig} after line {n}'):
                    self.restore(running)
                    subprocess.run(['/bin/sh', copy], capture_output=True, timeout=30)
                    cut = self.snapshot()
                    self.put(self.beat_path, '')   # the harness goes on
                    os.utime(self.beat_path, (self.start,) * 2)
                    self.launchd()
                    if self.off() == '1':   # only an untouched hold that is still watched
                        self.assertTrue(os.path.exists(self.path('loaded')) and os.path.isfile(self.held))
                        self.assertFalse(os.path.exists(self.state_file('stop')))
                    self.unbeat()
                    self.launchd()
                    self.assertEqual(self.off(), '0')
                    self.restore(cut)   # a reboot: launchd loads what has a plist
                    self.say('boot', str(self.start + 30))
                    self.say('now', str(self.start + 60))
                    plist = self.path('root', 'Library', 'LaunchDaemons', 'local.claude-awake.plist')
                    if os.path.isfile(plist):
                        self.say('loaded', '')
                    elif os.path.exists(self.path('loaded')):
                        os.remove(self.path('loaded'))
                    self.launchd()
                    self.assertEqual(self.off(), '0')
                    self.restore(cut)
                    self.run_script(os.path.join(LID, name))
                    self.assertEqual(self.off(), '0')
                    check()
                    shutil.rmtree(cut[0])

    def test_r14_install_interrupted_at_any_step_leaves_no_unwatched_hold(self):
        def installed():
            self.assertTrue(os.path.isfile(self.helper_path) and os.path.exists(self.path('loaded')))
            self.assertFalse(os.path.exists(self.state_file('stop')))
        self.interrupted('install.sh', installed)

    def test_r14_uninstall_interrupted_at_any_step_leaves_no_unwatched_hold(self):
        def removed():
            self.assertFalse(os.path.exists(os.path.dirname(self.held)) or os.path.exists(self.helper_path)
                             or os.path.exists(self.path('loaded')))
        self.interrupted('uninstall.sh', removed)

    def test_r13_an_unreadable_lid_turns_sleep_on_and_keeps_the_record(self):
        self.beat()
        self.say('failioreg', '')
        self.put(self.beat_path, '')
        self.say('now', str(int(time.time())))
        self.run_script(self.helper_path, code=1)
        self.assertEqual((self.off(), os.path.exists(self.held)), ('0', True))
        os.remove(self.path('failioreg'))
        os.remove(self.beat_path)
        self.say('clamshell', SHUT)
        self.forget_log()
        self.helper()
        self.assertFalse(os.path.exists(self.held))
        self.assertIn('pmset sleepnow', self.log())

    def test_r12_install_and_uninstall_wait_for_the_old_helper_to_stop(self):
        for script in ('install.sh', 'uninstall.sh'):
            with self.subTest(script):
                self.beat()
                self.forget_log()
                self.say('running', '2')
                self.run_script(os.path.join(LID, script))
                self.assertEqual(self.log().count('launchctl print system/local.claude-awake'), 3)
                # sleep is turned on again once it is gone, as a run in flight could have turned it off
                self.assertIn('pmset -a disablesleep 0', self.log().rsplit('launchctl print', 1)[1])

    def test_r14_install_and_uninstall_stop_if_the_old_helper_never_does(self):
        self.beat()
        for script in ('install.sh', 'uninstall.sh'):
            with self.subTest(script):
                self.forget_log()
                self.say('running', '1000')
                self.run_script(os.path.join(LID, script), code=1)
                self.assertEqual(self.off(), '0')
                self.assertTrue(os.path.isfile(self.state_file('stop')))   # the old helper holds no more
                self.assertTrue(os.path.isfile(self.helper_path) and os.path.isfile(self.held))

    def test_r14_the_record_is_kept_while_sleep_stays_off(self):
        self.beat()
        self.say('stick', '')
        for script in ('install.sh', 'uninstall.sh'):
            with self.subTest(script):
                self.run_script(os.path.join(LID, script), code=1)
                self.assertEqual((self.off(), os.path.exists(self.held)), ('1', True))

    def test_r14_uninstall_gets_past_a_folder_at_the_heartbeat(self):
        os.makedirs(os.path.join(self.beat_path, 'x'))
        self.run_script(os.path.join(LID, 'uninstall.sh'))
        self.assertFalse(os.path.exists(os.path.dirname(self.held)))

    def test_r14_a_failed_bootstrap_leaves_no_helper(self):
        self.say('failboot', '')
        self.run_script(os.path.join(LID, 'install.sh'), code=1)
        plist = self.path('root', 'Library', 'LaunchDaemons', 'local.claude-awake.plist')
        self.assertEqual((os.path.exists(self.helper_path), os.path.exists(plist)), (False, False))

    def test_r14_the_helper_takes_nothing_from_a_caller(self):
        self.put(self.beat_path, 'disablesleep 0; touch ' + self.path('owned'))
        self.helper()
        self.run_script(self.helper_path, '-a', 'disablesleep', '0')
        self.assertEqual(self.off(), '1')
        self.assertFalse(os.path.exists(self.path('owned')))

    def test_r14_install_turns_sleep_on_first_and_says_so(self):
        self.say('off', '1')
        out = self.run_script(os.path.join(LID, 'install.sh'))
        self.assertIn('disablesleep 0', out)
        self.assertEqual(self.off(), '0')
        log = self.log()
        self.assertLess(log.index('pmset -a disablesleep 0'), log.index('launchctl bootstrap system'))
        plist = self.path('root', 'Library', 'LaunchDaemons', 'local.claude-awake.plist')
        with open(plist) as f:
            self.assertIn(f'<string>{self.beat_path}</string>', f.read())

    def test_r14_uninstall_turns_sleep_on_only_if_the_helper_had_it_off(self):
        script = os.path.join(LID, 'uninstall.sh')
        self.beat()
        self.run_script(script)
        self.assertEqual((self.off(), os.path.exists(self.helper_path), os.path.exists(self.beat_path)), ('0', False, False))
        self.assertFalse(os.path.exists(os.path.dirname(self.held)))
        self.say('off', '1')   # a setting of the user's own
        self.forget_log()
        self.run_script(script)
        self.assertNotIn('disablesleep', self.log())
        self.assertEqual(self.off(), '1')

    def test_r14_uninstall_keeps_its_files_when_sleep_cannot_be_turned_on(self):
        self.beat()
        self.say('failset', '')
        self.run_script(os.path.join(LID, 'uninstall.sh'), code=1)
        self.assertTrue(os.path.isfile(self.helper_path) and os.path.isfile(self.held))

    def test_r14_as_root_the_scripts_ignore_the_fakes(self):
        trap = self.put(self.path('trap', 'tool'), f'#!/bin/sh\necho "$0 $*" >> "{self.path("trapped")}"\nexit 1\n')
        os.chmod(trap, 0o755)
        root_id = self.put(self.path('trap', 'id'), '#!/bin/sh\n[ "$1" = -u ] && { echo 0; exit; }\n'
                           f'echo "u:*:501:20::0:0:U:{self.path("trap")}:/bin/zsh"\n')
        os.chmod(root_id, 0o755)
        real = ('/usr/bin/pmset', '/usr/sbin/ioreg', '/usr/bin/notifyutil', '/usr/sbin/sysctl', '/bin/date',
                '/bin/launchctl', '/usr/sbin/chown')
        for name in ('claude-awake.sh', 'install.sh', 'uninstall.sh'):
            with self.subTest(name):
                with open(os.path.join(LID, name)) as f:
                    text = f.read()
                text = text.replace('/Library/', self.path('trap', 'Library') + '/')
                text = text.replace('/var/db/claude-awake', self.path('trap', 'state'))
                for tool in real:
                    text = text.replace(tool, trap)
                text = text.replace('/usr/bin/id', root_id)
                for tool in (*real, '/usr/bin/id'):
                    self.assertNotIn(tool, text)
                self.put(self.path('trap', 'state', 'held'), '')
                if os.path.exists(self.path('trapped')):
                    os.remove(self.path('trapped'))
                self.forget_log()
                subprocess.run(['/bin/sh', self.put(self.path('trap', name), text)], capture_output=True, timeout=30)
                self.assertTrue(os.path.exists(self.path('trapped')))   # it went to the "real" tools
                self.assertEqual((self.log(), self.off()), ('', '0'))


class CommandJob(Lid):
    def test_r14_a_running_command_job_keeps_the_heartbeat(self):
        child = subprocess.Popen(['sleep', '60'])
        self.addCleanup(lambda: (child.kill(), child.wait()))
        self.job(command=['x'], pid=child.pid)
        self.ps(child.pid, 1, 'sh -c x')
        awake.check()
        self.assertBeat(True)
        self.power(BATTERY.format(10))
        awake.check()
        self.assertBeat(False)


class NotInstalled(Lid):
    install = False

    def test_r15_without_the_helper_there_is_no_heartbeat_and_one_short_line(self):
        self.agent()
        awake.check()
        self.assertBeat(False)
        self.assertEqual(awake.lid_line(), 'Lid closed: not set up.')
        self.assertIn('Lid closed: not set up.', agentview.screen(
            state=self.state, projects=os.path.join(self.cfg, 'projects')))
        for call in ('-g live', 'disablesleep', 'sleepnow'):
            self.assertNotIn(call, self.log())


if __name__ == '__main__':
    unittest.main()
