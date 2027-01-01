"""What an orchestrator may reach and hand back, and the save skill path."""
import json, os, re, subprocess, sys, unittest, unittest.mock
from testkit import HERE, pre, own_state, ROOT, burst, route, project


class OrchestratorWeb(unittest.TestCase):
    """An orchestrator does not open the web from Bash, and the main chat and orchestrators never start `web-fetch`."""
    n = 0

    def setUp(self):
        own_state(self)
        OrchestratorWeb.n += 1
        self.sid = f'ow{OrchestratorWeb.n}'

    def bash(self, command, agent_type='orchestrator', agent_id='o1'):
        extra = {k: v for k, v in (('agent_id', agent_id), ('agent_type', agent_type)) if v}
        return route.decide(pre('Bash', self.sid, tool_input={'command': command}, **extra))

    def refused(self, out):
        return (out or {}).get('hookSpecificOutput', {}).get('permissionDecision') == 'deny'

    def test_network_commands_are_refused_with_the_searcher_named(self):
        for command in ('curl https://example.com', 'wget http://example.com/x', 'http GET example.com',
                        'https example.com/a', 'httpie example.com', 'xh example.com', 'nc example.com 80',
                        'ncat example.com 443', 'netcat example.com 80', 'socat - TCP:example.com:80',
                        'telnet example.com 23', 'aria2c https://example.com/f', 'lynx -dump https://example.com',
                        'w3m https://example.com', 'links https://example.com', 'ftp example.com',
                        'sftp user@example.com', 'scp f.txt user@example.com:/tmp', 'ssh user@example.com ls',
                        'rsync -a dir/ example.com:dir/', 'rsync -a dir/ rsync://example.com/m',
                        'curl -s -H "Accept: x" -o out.json https://api.example.com/v1',
                        'curl --url https://example.com', 'curl example.com', 'wget -qO- example.com'):
            out = self.bash(command)
            self.assertTrue(self.refused(out), command)
            self.assertIn('`web-researcher`', out['hookSpecificOutput']['permissionDecisionReason'], command)

    def test_dodges_are_refused(self):
        for command in ("'curl' https://example.com", '"cu"rl https://example.com', 'c\\url https://example.com',
                        '/usr/bin/curl https://example.com', './curl https://example.com', '~/bin/wget example.com',
                        'CURL https://example.com', 'env curl https://example.com', 'env -i curl https://example.com',
                        'env -i FOO=x curl https://example.com', 'command curl https://example.com',
                        'exec curl https://example.com', 'builtin curl https://example.com',
                        'sudo curl https://example.com', 'sudo -u root curl https://example.com',
                        'nohup curl https://example.com', 'time curl https://example.com', 'nice -n 5 curl x.com',
                        'nice curl x.com', 'timeout 5 curl https://example.com', 'timeout -s KILL 5s curl x.com',
                        'echo x.com | xargs curl', 'xargs -I{} curl {} < urls.txt', 'stdbuf -oL curl x.com',
                        'stdbuf -o L curl x.com', 'FOO=1 curl https://example.com', 'A=1 B=2 curl x.com',
                        'ls; curl x.com', 'ls && curl x.com', 'false || curl x.com', 'ls | curl x.com',
                        'sleep 1 & curl x.com', 'ls\ncurl x.com', '(curl x.com)', 'echo $(curl x.com)',
                        'echo `curl x.com`', '{ curl x.com; }', 'echo "$(curl x.com)"', 'x=$(curl x.com)',
                        'sh -c "curl x.com"', "bash -c 'curl x.com'", 'zsh -c "curl x.com"', 'bash -lc "curl x.com"',
                        'eval "curl x.com"', 'eval curl x.com', 'sh -c "sh -c \\"curl x.com\\""',
                        'curl https://EXAMPLE.com', 'curl HTTPS://Example.COM', 'curl $URL', 'curl "$URL"',
                        'curl ${URL}', 'curl -K urls.cfg', 'curl --config urls.cfg', 'curl --url @urls.txt',
                        'curl http://localhost@evil.com', 'curl http://evil.com#@localhost', 'curl http://127.0.0.1.evil.com',
                        'curl --resolve localhost:80:1.2.3.4 http://localhost', 'curl -x evil.com:8080 http://localhost',
                        'http_proxy=http://evil.com curl http://localhost', 'curl>out x.com', 'cat <(curl x.com)',
                        'echo x.com | sh', 'bash <<EOF\ncurl x.com\nEOF', '=curl x.com', 'cur? x.com', '$CMD x.com',
                        "$'\\x63url' x.com", 'find . -exec curl x.com \\;', 'busybox wget x.com',
                        'python3 -c "import urllib.request; urllib.request.urlopen(\'https://x.com\')"',
                        "python -c 'import requests; requests.get(\"http://x.com\")'",
                        "python3 -c 'import socket; socket.create_connection((\"x.com\", 80))'",
                        "python3 -c 'import http.client'", "node -e 'fetch(\"https://x.com\")'",
                        "node -e 'require(\"https\").get(\"https://x.com\")'", "ruby -e 'require \"net/http\"'",
                        "perl -MLWP::Simple -e 'get(\"http://x.com\")'", "perl -e 'use LWP::Simple'",
                        "php -r 'file_get_contents(\"https://x.com\");'", "python3 -c 'import os; os.system(\"curl x.com\")'",
                        'python3 - <<EOF\nimport urllib.request\nEOF', 'echo "import socket" | python3',
                        'exec 3<>/dev/tcp/example.com/80', 'cat < /dev/tcp/example.com/80', 'echo hi > /dev/udp/1.2.3.4/53',
                        'curl "http://local"host.evil.com', 'ssh -o ProxyCommand="curl x.com" localhost',
                        'curl "unclosed', 'env -S "curl x.com"', 'sudo -s curl x.com', 'nohup env curl x.com &'):
            self.assertTrue(self.refused(self.bash(command)), command)

    def test_local_calls_and_ordinary_commands_pass(self):
        for command in ('git push', 'git push origin main', 'git fetch', 'git status', 'git log --oneline -5',
                        'git diff HEAD~1', 'gh pr create --title x --body y', 'gh api repos/a/b', 'gh issue list',
                        'python3 harness/guard/tests.py', 'python3 harness/guard/tests.py OrchestratorWeb',
                        'curl http://localhost:3000/x', 'curl -s 127.0.0.1:8080', 'curl http://[::1]:5000',
                        'curl -s -o /dev/null -w "%{http_code}" http://localhost:3000/health',
                        'curl -X POST -H "Content-Type: application/json" -d \'{"a":1}\' http://127.0.0.1:8000/api',
                        'curl http://LOCALHOST:3000', 'wget -qO- http://localhost:8080', 'http :3000/x',
                        'http GET localhost:3000/x Accept:application/json', 'nc -z localhost 8080',
                        'ssh localhost ls', 'grep -n curl route.py', 'git log --grep wget', 'cat notes-about-curl.md',
                        'echo curl', 'ls ~/bin/curl-scripts', 'rsync -a src/ dst/', 'scp a.txt b.txt',
                        'cat > notes.md <<EOF\ncurl is a tool\nwget x.com\nEOF', 'echo hi # curl x.com',
                        'node scripts/build.js', 'python3 -c "print(1 + 1)"', 'npm test', 'ls -la; git status && echo ok',
                        'echo "$(git rev-parse HEAD)"', 'timeout 60 python3 tests.py', 'env FOO=1 python3 x.py',
                        'command -v curl', 'which curl', 'sh scripts/run.sh', 'bash -c "git status"',
                        'curl http://127.0.0.1:8080/a?b=1', 'FOO=bar make build',
                        'cd "/path with space" && git status --short && git log --oneline -5',
                        'python3 /home/u/.claude/harness/guard/project.py --progress "step 2 done"',
                        'grep -n "curl\\|wget" file', 'sed -n 1,20p file', 'ls; wc -l a b', 'gh pr list'):
            out = self.bash(command)
            self.assertFalse(self.refused(out), (command, out))

    def test_other_agents_and_the_main_chat_are_not_touched_by_this_rule(self):
        for kind, agent in (('worker-sonnet', 'w1'), ('engineering-worker', 'w2'), ('web-researcher', 'w3'), (None, 'w4')):
            self.assertIsNone(self.bash('curl https://example.com', agent_type=kind, agent_id=agent), kind)
        with unittest.mock.patch.dict(os.environ, CLAUDE_MAIN_TOOLS='all'):
            self.assertIsNone(self.bash('curl https://example.com', agent_type=None, agent_id=None))
        out = self.bash('curl https://example.com', agent_type=None, agent_id=None)   # main's own tool limit, as before
        self.assertNotIn('does not open the web from Bash', json.dumps(out))

    def test_an_error_inside_the_check_refuses_for_the_orchestrator(self):
        with unittest.mock.patch.object(route, 'shell_commands', side_effect=RuntimeError('boom')):
            self.assertTrue(self.refused(self.bash('git status')))
            self.assertIsNone(self.bash('git status', agent_type='worker-sonnet', agent_id='w1'))

    def spawn_web_fetch(self, **extra):
        args = {'subagent_type': 'web-fetch', 'prompt': os.urandom(8).hex(), 'description': 'Read a page'}
        return route.decide(pre('Agent', self.sid, tool_input=args, **extra))

    def test_web_fetch_is_refused_for_the_main_chat_and_orchestrators(self):
        for extra in ({}, {'agent_id': 'o1', 'agent_type': 'orchestrator'}):
            out = self.spawn_web_fetch(**extra)
            self.assertTrue(self.refused(out), extra)
            self.assertIn('`web-researcher`', out['hookSpecificOutput']['permissionDecisionReason'])
        for env in ({'CLAUDE_MAIN_TOOLS': 'all'}, {}):
            with unittest.mock.patch.dict(os.environ, env):
                route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': self.sid, 'prompt': '/quick read x'})
                out = self.spawn_web_fetch()
                self.assertIn('`web-researcher`', out['hookSpecificOutput']['permissionDecisionReason'], env)
        task = route.decide(pre('Task', self.sid + 't', tool_input={'subagent_type': 'web-fetch', 'prompt': 'p'}))
        self.assertTrue(self.refused(task))

    def test_web_fetch_from_another_worker_is_left_alone(self):
        self.assertFalse(self.refused(self.spawn_web_fetch(agent_id='w1', agent_type='worker-sonnet')))
        self.assertIsNone(route.decide(pre('WebFetch', self.sid, agent_id='w1', agent_type='worker-sonnet')))

    TIMED = ('import sys, time; sys.path.insert(0, sys.argv[1]); import route; route.NET_BUDGET = 1e9; c = sys.stdin.read(); '
             't = time.process_time(); out = route.orchestrator_net(c); print(int(bool(out)), time.process_time() - t)')

    def timed(self, command):
        """orchestrator_net() in its own process, so that a runaway pattern fails the test instead of hanging it.
        Timed in CPU seconds with the check's own time budget off: the budget counts wall seconds, so on a busy machine
        it would end a slow check before its CPU time passed the bound."""
        p = subprocess.run([sys.executable, '-c', self.TIMED, HERE], input=command, capture_output=True, text=True,
                           timeout=20, check=True)
        out, took = p.stdout.split()
        return out == '1', float(took)

    def test_long_adversarial_commands_stay_quick_and_still_refuse(self):
        n = 100_000
        for command, refused in ((('"' * n), None), (("'" * n), None), (('\\' * n), None), (('$(' * (n // 2)), True),
                                 (('`' * n), None), (('(' * n) + 'curl x.com', True), (('env ' * (n // 4)) + 'curl x.com', True),
                                 (('A=1 ' * (n // 4)) + 'curl x.com', True), (('sh -c "' * (n // 7)), True),
                                 (('eval ' * (n // 5)) + 'curl x.com', True), (('<<a\n' * (n // 4)), None),
                                 (('curl ' * (n // 5)), True), (('ls; ' * (n // 4)) + 'curl x.com', True),
                                 (('${' * (n // 2)), None), (('"$(' * (n // 3)), True), (('x ' * (n // 2)) + '| curl x.com', True),
                                 ('python3 -c "' + 'a' * n + ' socket"', True), ('curl http://' + '[' * n, True),
                                 ('echo ' + 'http://' * (n // 7), False), (('timeout 5 ' * (n // 10)) + 'curl x.com', True)):
            got, took = self.timed(command)
            self.assertLess(took, 2.0, command[:30])
            if refused is not None:
                self.assertEqual(got, refused, command[:30])

    def test_an_oversized_command_is_refused(self):
        self.assertTrue(self.refused(self.bash('echo ' + 'a' * (route.NET_CAP + 1))))

    def test_test_brackets_are_the_test_command_not_a_glob(self):
        for command in ('[ -d docs/work ] || mkdir -p docs/work', 'if [ -f README.md ]; then echo y; fi',
                        '[[ -f x ]] && echo y', '[ -n "$X" ] || exit 1'):
            self.assertFalse(self.refused(self.bash(command)), command)
        self.assertTrue(self.refused(self.bash('[ -f x ] && curl evil.com')))

    def test_an_interpreter_reading_stdin_is_judged_by_its_own_input(self):
        for command in ("git fetch origin\npython3 - <<'EOF'\nprint(1)\nEOF", "python3 <<< 'print(1)'",
                        "echo 'print(1)' | python3", "curl localhost\npython3 - <<EOF\nprint(1)\nEOF"):
            self.assertFalse(self.refused(self.bash(command)), command)
        for command in ('python3 - <<EOF\nimport socket\nEOF', 'cat x.py | python3', 'python3 < x.py',
                        'python3 <<< "$CODE"', 'python3', 'cat <<EOF | python3\nimport socket\nEOF',
                        "python3 <<< 'import socket'", 'echo "import socket" | python3 -'):
            self.assertTrue(self.refused(self.bash(command)), command)

    def test_repeated_interpreters_and_commands_stay_linear(self):
        for command, refused in ((('python3;' * 20000), True), (('curl localhost;' * 13000), False),
                                 (("python3 -c 'print(1)';" * 8000), False),
                                 (('python3;' * 9000) + ' openssl s_client -connect example.com:443', True)):
            got, took = self.timed(command)
            self.assertLess(took, 2.0, command[:30])
            self.assertEqual(got, refused, command[:30])

    def test_wrappers_option_values_modules_and_remote_commands_are_read(self):
        for command in ("uv run python -c 'import urllib.request as u; u.urlopen(\"https://example.com\")'",
                        'uv run --with requests curl x.com', 'poetry run curl x.com', 'pipx run httpie x.com',
                        'npx -y httpie x.com', 'bunx httpie x.com', 'pnpm dlx httpie x.com', 'pnpm exec curl x.com',
                        'yarn dlx httpie x.com', "npx -c 'curl x.com'",
                        "python3 -X utf8 -c 'import socket'", "python3 -W ignore -c 'import socket'",
                        'ruby -rsocket -e 1', 'ruby -rnet/http -e 1', 'ruby -r socket -e 1', 'ruby -e 1 -rsocket',
                        "perl -MLWP::Simple -e 'get(1)'", 'perl -MIO::Socket -e 1', 'node -r https -e 1',
                        'function f { curl evil.com; }; f', 'watch curl x.com', "watch -n 1 'curl x.com'",
                        'script -q /dev/null curl x.com', "script -c 'curl x.com' /dev/null", 'flock /tmp/l curl x.com',
                        "flock -c 'curl x.com' /tmp/l", 'strace -f curl x.com', 'strace -e trace=network curl x.com',
                        'parallel curl ::: x.com', "parallel 'curl {}' ::: x.com", 'parallel curl localhost ::: x.com',
                        'ssh localhost curl evil.com', "ssh localhost 'curl evil.com'", 'ssh localhost curl -L evil.com'):
            self.assertTrue(self.refused(self.bash(command)), command)
        for command in ('uv run pytest', 'poetry run python tests.py', 'npx prettier --check .', 'ruby -rjson -e 1',
                        'perl -Mstrict -e 1', 'python3 -X utf8 tests.py', 'watch -n 5 git status',
                        'flock /tmp/l git status', 'ssh localhost ls -la', 'strace -f ls', 'parallel echo ::: a b',
                        'python3 -m pytest -q'):
            self.assertFalse(self.refused(self.bash(command)), command)

    def test_dev_tcp_redirect_targets_are_read_after_unquoting(self):
        for command in ("exec 3<>/dev/tc''p/example.com/80", 'exec 3<>/dev/t\\cp/example.com/80',
                        'cat < "/dev/tcp/example.com/80"', ">/dev/tc''p/example.com/80"):
            self.assertTrue(self.refused(self.bash(command)), command)
        self.assertFalse(self.refused(self.bash("exec 3<>/dev/tc''p/localhost/80")))

    def test_shift_inside_arithmetic_is_not_a_heredoc(self):
        self.assertTrue(self.refused(self.bash('x=$((1<<2))\ncurl example.com\n2')))
        self.assertTrue(self.refused(self.bash('((y=1<<2))\ncurl example.com\n2')))
        self.assertFalse(self.refused(self.bash('x=$((1<<2))\necho $x')))

    def test_an_unreadable_command_says_so_instead_of_naming_the_web(self):
        for command in ('"$PYTHON" tests.py', 'curl "unclosed', 'echo ' + 'a' * (route.NET_CAP + 1), 'cur? x.com'):
            reason = self.bash(command)['hookSpecificOutput']['permissionDecisionReason']
            self.assertIn('could not be checked for network use', reason, command)
            self.assertIn('`web-researcher`', reason, command)
            self.assertNotIn('does not open the web', reason, command)
        with unittest.mock.patch.object(route, 'shell_commands', side_effect=RuntimeError('boom')):
            self.assertIn('could not be checked', self.bash('git status')['hookSpecificOutput']['permissionDecisionReason'])
        self.assertIn('does not open the web', self.bash('curl x.com')['hookSpecificOutput']['permissionDecisionReason'])

    def test_curl_and_wget_info_flags_pass(self):
        for command in ('curl --version', 'curl -h', 'curl --help', 'wget --help', 'wget --version'):
            self.assertFalse(self.refused(self.bash(command)), command)
        self.assertTrue(self.refused(self.bash('curl --help x.com')))

    def assert_refused(self, commands):
        for command in commands:
            self.assertTrue(self.refused(self.bash(command)), command)

    def assert_passes(self, commands):
        for command in commands:
            out = self.bash(command)
            self.assertFalse(self.refused(out), (command, out))

    def test_unquoted_heredoc_bodies_are_read_for_substitutions(self):   # B1
        self.assert_refused(('cat <<EOF\n$(curl x.com)\nEOF', 'echo <<EOF\n$(curl x.com)\nEOF',
                             'tee out <<EOF\n$(curl x.com)\nEOF', '<<EOF\n$(curl x.com)\nEOF',
                             'cat <<EOF\n`curl x.com`\nEOF', 'cat <<-EOF\n\t$(curl x.com)\n\tEOF',
                             'x=$(cat <<EOF\n$(curl x.com)\nEOF\n)',
                             'python3 - <<EOF\nprint("""$(c\\url x.com)""")\nEOF',
                             'cat <<EOF\na "$(curl x.com)" b\nEOF'))
        self.assert_passes(("cat <<'EOF'\n$(curl x.com)\nEOF", 'cat <<"EOF"\n$(curl x.com)\nEOF',
                            'cat <<\\EOF\n$(curl x.com)\nEOF', 'cat > n.md <<EOF\nhead $(git rev-parse HEAD)\nEOF',
                            "cat <<EOF\nit's a \"note\" with $HOME and `date`\nEOF"))

    def test_arithmetic_that_is_really_a_command_substitution_is_read(self):   # M1
        self.assert_refused(("echo $((python3 <<<'import socket;socket.create_connection((\"x.com\",80))') )",
                             'echo $((curl x.com) )', 'x=$((curl x.com))'))
        self.assert_passes(('x=$((1<<2))', 'echo $((i+1))', 'echo $(( $(wc -l < f) + 1 ))', '((i++))',
                            'echo $((a * (b + 1)))', 'for ((i=0; i<3; i++)); do echo $i; done'))

    def test_package_runner_options_before_the_subcommand_are_skipped(self):   # M2
        self.assert_refused(('uv --directory x run curl x.com', 'poetry -C x run curl x.com',
                             'pipx --verbose run httpie x.com', 'npm --yes exec -- curl x.com',
                             'pnpm --dir x dlx curl x.com', 'uv tool run httpie x.com', 'npm x -- curl x.com',
                             'yarn exec curl x.com', 'bun --cwd x x curl x.com', 'uv --quiet run -- curl x.com'))
        self.assert_passes(('uv run pytest', 'npx tsc', 'uv --directory x run pytest', 'npm --prefix x run build',
                            'yarn test', 'uv tool run ruff check .', 'npm run lint', 'poetry -C x run python t.py'))

    def test_python_module_names_are_checked(self):   # M3
        self.assert_refused(('python3 -m httpie GET x.com', 'python3 -m wget x.com', 'python3 -m http.server',
                             'python3 -mhttpie x.com'))
        self.assert_passes(('python3 -m unittest', 'python3 -m pytest', 'python3 -m json.tool f.json',
                            'python3 -m venv .venv'))

    def test_ansi_c_quoted_redirect_targets_are_decoded(self):   # M4
        self.assert_refused(("cat < $'/dev/\\164cp/x.com/80'", "cat < $'/dev/\\x74cp/x.com/80'",
                             "cat < $'/dev/\\u0074cp/x.com/80'", "exec 3<>$'/dev/tcp/x.com/80'"))
        self.assert_passes(('ls 2>/dev/null', 'echo hi > out.txt', 'echo hi >> "$LOG"', "echo $'a\\tb'",
                            "exec 3<>$'/dev/tcp/localhost/80'"))

    def test_more_network_libraries_in_inline_code_are_refused(self):   # M5
        self.assert_refused(("python3 -c 'from http import client; client.HTTPSConnection(\"x.com\").request(\"GET\",\"/\")'",
                             "python3 -c 'import asyncio; asyncio.run(asyncio.open_connection(\"x.com\",80))'",
                             "python3 -c 'import ssl; ssl.get_server_certificate((\"x.com\",443))'",
                             "python3 -c 'import imaplib; imaplib.IMAP4_SSL(\"x.com\")'",
                             "python3 -c 'import poplib'", "python3 -c 'import urllib3'",
                             "node -e 'require(\"node:net\").connect(80,\"x.com\")'",
                             "node -e 'new WebSocket(\"x\")'", "ruby -e 'require \"socket\"; TCPSocket.new(\"x.com\",80)'",
                             "ruby -e 'Net::HTTP.get(1)'"))
        self.assert_passes(("python3 -c 'import json, os, re; print(1)'", "python3 -c 'print(\"sslv\")'"))

    def test_double_brackets_keep_their_and_or_inside(self):   # M6
        self.assert_passes(('[[ -n "$x" && $y == z ]] && echo ok', '[[ a || b ]] || echo no',
                            'if [[ -f a && -d b ]]; then echo y; fi'))
        self.assert_refused(('[[ -n "$(curl x.com)" && 1 ]] && echo ok', '[[ a && b ]] && curl x.com',
                             '[[ a ]]x && curl x.com'))

    def test_case_patterns_are_not_command_words(self):   # m1
        self.assert_passes(('case $x in a) echo a;; *) echo b;; esac', 'case "$1" in -h|--help) echo h ;; esac',
                            'case $x in\n  *.py) wc -l "$x";;\n  [ab]*) echo y;;\nesac'))
        self.assert_refused(('case $x in *) curl x.com;; esac', 'case $x in a) echo a;; esac; curl x.com'))

    def test_curl_and_wget_short_version_flag_passes(self):   # m2
        self.assert_passes(('curl -V', 'wget -V'))
        self.assert_refused(('curl -V x.com',))

    def test_ssh_forwarding_hosts_are_checked(self):   # m3
        self.assert_refused(('ssh -N -L 8080:x.com:80 localhost', 'ssh -W x.com:80 localhost',
                             'ssh -R 9000:x.com:22 localhost', 'ssh -D 1080 localhost', 'ssh -L8080:x.com:80 localhost',
                             'ssh -NL 8080:x.com:80 localhost'))
        self.assert_passes(('ssh -N -L 8080:localhost:80 localhost', 'ssh -W 127.0.0.1:22 localhost',
                            'ssh -L 127.0.0.1:8080:localhost:80 localhost', 'ssh -L [::1]:8080:[::1]:80 localhost'))

    def test_round_two_ordinary_commands_pass(self):
        self.assert_passes(('cd "/path with space" && git fetch && git push', 'gh pr view 3',
                            'python3 /x/project.py --progress a b "R1 built"', 'find . -name "*.py" -exec wc -l {} \\;',
                            "awk '{print $1}' f", "python3 - <<'EOF'\nimport json, os, re\nprint(json.dumps({}))\nEOF",
                            'for f in *.py; do wc -l "$f"; done', 'git show $(git rev-parse HEAD)',
                            'rm -f x 2>/dev/null || true', '[ -d x ] || mkdir -p x', 'echo $((1<<2))'))

    def test_unquoted_heredoc_with_many_substitutions_stays_quick(self):
        n = route.NET_CAP // 12
        got, took = self.timed('cat <<EOF\n' + '$(echo x) ' * n + '\nEOF')
        self.assertLess(took, 2.0)
        self.assertFalse(got)
        got, took = self.timed('cat <<EOF\n' + '$(echo x) ' * n + '$(curl x.com)\nEOF')
        self.assertLess(took, 2.0)
        self.assertTrue(got)

    def test_many_double_brackets_stay_quick(self):   # round 3 B1
        for command, refused in (('! ' * 30000 + '[[ ' * 30000 + '; curl x.com', True), ('[[ ' * 66000, True),
                                 ('case a in ' * 20000, None)):
            got, took = self.timed(command)
            self.assertLess(took, 3.0, command[-20:])
            if refused is not None:
                self.assertEqual(got, refused, command[-20:])

    def test_a_check_past_its_time_budget_is_refused_as_unread(self):   # round 3 B1
        with unittest.mock.patch.object(route, 'NET_BUDGET', 0.0):
            out = self.bash('ls; ' * 5000 + 'git status')
        self.assertTrue(self.refused(out))
        self.assertIn('could not be checked', out['hookSpecificOutput']['permissionDecisionReason'])
        self.assertFalse(self.refused(self.bash('ls; ' * 5000 + 'git status')))

    def test_arithmetic_that_closes_as_a_command_is_not_math(self):   # round 3 M1, m1
        self.assert_refused(('x=curl; echo $(($x + x.com) )', 'x=curl; (($x + x.com) )',
                             'x=curl; echo $(( $x - x.com ) )'))
        self.assert_passes(('echo $(( (1+2) * 3 ))', 'echo $(((1+2)))', '(( i++ ))', 'echo $(( $(wc -l < f) + 1 ))',
                            'x=$((1<<2))', 'echo $(( (a) ))'))

    def test_escaped_backticks_inside_backticks_are_refused(self):   # round 3 M2
        self.assert_refused(('echo `echo \\`curl x.com\\` `', 'echo "`echo \\`curl x.com\\``"',
                             'cat <<EOF\n`echo \\`curl x.com\\``\nEOF', 'echo `echo "\\`curl x.com\\`"`'))
        self.assert_passes(('echo `date`', 'echo "\\`not a command\\`"', 'echo \\`x\\`'))

    def test_unknown_runner_options_do_not_hide_the_command(self):   # round 3 M3
        self.assert_refused(('uv run --color always curl x.com', 'uv run --prerelease allow curl x.com',
                             'uvx --color always httpie x.com', 'npm exec --workspace a -- curl x.com',
                             'npx --registry r curl x.com', 'pnpm dlx --reporter silent curl x.com',
                             'uv tool -q run httpie x.com'))
        self.assert_passes(('uv run pytest', 'uv run --with x pytest', 'npx tsc', 'npx --yes tsc',
                            'uv run --color always pytest -q', 'uv tool -q run ruff check .'))

    def test_ssh_forwards_given_as_config_options_are_checked(self):   # round 3 M4
        self.assert_refused(('ssh -o LocalForward="8080 x.com:80" localhost', 'ssh -o DynamicForward=1080 localhost',
                             'ssh -oRemoteForward="9000 x.com:22" localhost', 'ssh -o localforward=8080:x.com:80 localhost',
                             'ssh -o "RemoteForward 9000 x.com:22" localhost', 'ssh -odynamicforward=1080 localhost'))
        self.assert_passes(('ssh -o LocalForward="8080 localhost:80" localhost', 'ssh -o BatchMode=yes localhost ls',
                            'ssh -o LocalForward=8080:127.0.0.1:80 localhost'))

    def test_python_module_dodges_are_refused(self):   # round 3 M5
        self.assert_refused(('python3 -Im httpie x.com', 'python3 -Bm wget x.com', 'python3 -um wget x.com',
                             'python3 -m cProfile -m httpie x.com', 'python3 -m pdb -m httpie x.com',
                             'python3 -m trace --trace -m httpie x.com', 'python3 -m profile -m wget x.com',
                             'python3 -m timeit "import socket"', 'python3 -m nntplib', 'python3 -m xmlrpc.client',
                             'python3 -m yt_dlp x', 'python3 -m gdown x', 'python3 -m huggingface_hub download x',
                             'python3 -Imhttpie x.com', 'python3 -m cProfile -o out -m httpie x.com'))
        self.assert_passes(('python3 -m unittest', 'python3 -Im pytest', 'python3 -m cProfile tests.py',
                            'python3 -m timeit "1+1"', 'python3 -I tests.py', 'python3 -m json.tool f.json'))

    def test_web_fetch_names_are_compared_loosely(self):
        for kind in ('Web-Fetch', ' web-fetch ', 'WEB-FETCH'):
            out = route.decide(pre('Agent', self.sid, tool_input={'subagent_type': kind, 'prompt': os.urandom(8).hex(),
                                                                  'description': 'Read'}))
            self.assertIn('`web-fetch` is off', json.dumps(out), kind)
            out = route.decide(pre('Agent', self.sid, agent_id='o1', agent_type=' Orchestrator',
                                   tool_input={'subagent_type': kind, 'prompt': os.urandom(8).hex(), 'description': 'R'}))
            self.assertIn('`web-fetch` is off', json.dumps(out), kind)


class SaveSkill(unittest.TestCase):
    def test_the_script_path_works_from_the_skill_folder(self):
        """Installed or not, and in any config dir: skills/save sits beside harness/ in both."""
        folder = os.path.join(ROOT, 'skills', 'save')
        with open(os.path.join(folder, 'writing.md')) as f:
            path = re.search(r'python3 "<this file\'s folder>/([^"]+)"', f.read()).group(1)
        self.assertTrue(os.path.samefile(os.path.join(folder, path), project.__file__))


class HandBack(unittest.TestCase):
    def test_both_sides_use_the_same_marker(self):
        for name in ('subagent.md', 'routing.md'):
            with open(os.path.join(os.path.dirname(HERE), 'rules', name)) as f:
                self.assertIn('`HANDED BACK:`', f.read(), name)

    @staticmethod
    def text(name):
        with open(os.path.join(ROOT, name)) as f:
            return f.read()

    def test_the_rules_name_the_main_chats_own_tools(self):
        own = re.search(r'Your own tools are ([^.]*)\. You may read skill files', self.text('harness/rules/main.md'))
        self.assertIsNotNone(own)
        self.assertEqual(set(re.findall('`([^`]+)`', own[1])), route.MAIN_TOOLS)

    def test_the_rules_give_the_limits_the_hook_holds(self):
        main = self.text('harness/rules/main.md')
        self.assertIn(f'each main chat at most {route.ORCHESTRATORS_AT_ONCE} orchestrators and {route.AGENTS_AT_ONCE} agents of '
                      f'its own at once, those orchestrators included, and {burst.AT_ONCE} agents and test runs at once across '
                      'all chats', main)
        for name, text in (('harness/rules/main.md', 'more than {} subagents and test runs at once'),
                           ('skills/heavy/SKILL.md', 'more than {} subagents and test runs at once'),
                           ('harness/rules/shared.md', 'more than {} agents at once'),
                           ('agents/orchestrator.md', 'the list, {} agents at once')):
            self.assertIn(text.format(burst.AT_ONCE), self.text(name), name)
        self.assertIn(f'at most {route.RUNNING["orchestrator"]} subagents running at once', self.text('agents/orchestrator.md'))
        self.assertIn(f'at most {route.ORCHESTRATOR_SPAWNS} spawns', self.text('agents/orchestrator.md'))
        self.assertIn(f'at most {route.RUNNING["other"]} subagents at once (an orchestrator {route.RUNNING["orchestrator"]})',
                      self.text('harness/rules/subagent.md'))

    def test_the_rules_head_off_the_refusals_seen_most(self):
        worker = self.text('harness/rules/subagent.md')
        for text in ('router, pause or level scripts', 'not Bash pipes or here documents', '`git commit`', 'edit lock'):
            self.assertIn(text, worker)
        self.assertRegex(self.text('skills/save/writing.md'), r'record again\. For `already recorded`, only take the second copy out\.')

    def test_the_rules_say_done_is_a_test_for_each_requirement(self):
        understand = re.search(r'(?m)^1\. \*\*Understand\.\*\*.*', self.text('harness/rules/main.md'))[0]
        self.assertRegex(understand, r'definition of done, a test or check for each requirement\. Given none, infer one, mark it `assumed`')
