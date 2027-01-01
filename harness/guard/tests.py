#!/usr/bin/env python3
"""Offline tests, no model calls: every test_*.py beside this file, each in its own process, several at once.

    python3 <this folder>/tests.py              everything
    python3 <this folder>/tests.py route        one file (test_route.py)
    python3 <this folder>/tests.py Route.test_x one class or test, in whichever file holds it
    -j N   how many files at once        -v   name each test as it runs

What the test files share is in testkit.py."""
import argparse, ast, concurrent.futures, glob, importlib, json, os, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# Half the cores, and no more than 8: the tests start processes of their own, some race the clock, and other work shares
# the machine. burst.py does not count test runs (only subagents and `claude -p`), so nothing else holds this back.
JOBS = max(1, min(8, (os.cpu_count() or 2) // 2))
COUNTS = ('run', 'failures', 'errors', 'skipped')
# Files so slow that each alone would set the wall time: each runs as this many processes, every n-th test in each.
SHARDS = {'test_record': 4}


def flat(suite):
    for t in suite:
        yield from flat(t) if isinstance(t, unittest.TestSuite) else [t]


def child(module, out, verbose, part, names):
    """Runs one file, or its part (index, of), in this process and writes its counts to `out`."""
    sys.path.insert(0, HERE)
    tests = importlib.import_module(module)
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(names, tests) if names else loader.loadTestsFromModule(tests)
    index, of = part
    if of > 1:
        suite = unittest.TestSuite(list(flat(suite))[index::of])
    r = unittest.TextTestRunner(verbosity=2 if verbose else 1).run(suite)
    with open(out, 'w') as f:
        json.dump({'run': r.testsRun, 'failures': len(r.failures) + len(r.unexpectedSuccesses), 'errors': len(r.errors),
                   'skipped': len(r.skipped)}, f)
    return 0 if r.wasSuccessful() else 1


def classes(path):
    """The classes a test file defines, read without importing it. A file that does not parse defines none."""
    try:
        with open(path, 'rb') as f:
            return {n.name for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef)}
    except SyntaxError:
        return set()


def pick(wanted):
    """{module: names in it, or [] for all of it}. Without `wanted`, every test file, the largest first."""
    paths = sorted(glob.glob(os.path.join(HERE, 'test_*.py')), key=os.path.getsize, reverse=True)
    files = {os.path.basename(p)[:-3]: p for p in paths}
    if not wanted:
        return {m: [] for m in files}
    picked, whole = {}, set()
    for want in wanted:
        head, _, rest = want.removesuffix('.py').rpartition('/')[2].partition('.')
        module = next((m for m in (head, f'test_{head}') if m in files), None)
        if module and not rest:
            picked[module] = []
            whole.add(module)
            continue
        if module:
            found, name = [module], rest
        else:
            found, name = [m for m, p in files.items() if head in classes(p)], want
        if not found:
            sys.exit(f'No test file or class is named {want!r}.')
        for m in found:
            if m not in whole:
                picked.setdefault(m, []).append(name)
    return picked


def run_file(module, names, verbose, part):
    """One file, or one part of it, in a child process with guard folders of its own: its counts (None if it never finished), what it
    printed and its seconds."""
    own = tempfile.mkdtemp(prefix='guard-tests-')
    try:
        os.mkdir(os.path.join(own, 'state'))
        env = dict(os.environ, CLAUDE_GUARD_STATE=os.path.join(own, 'state'),
                   CLAUDE_GUARD_QUEUE=os.path.join(own, 'queue'), CLAUDE_GUARD_PS=os.devnull)
        result, log, start = os.path.join(own, 'result.json'), os.path.join(own, 'log'), time.monotonic()
        with open(log, 'wb') as f:   # a file, not a pipe: a process a test leaves behind would hold a pipe open
            code = subprocess.run([sys.executable, os.path.abspath(__file__), '--child', module, result,
                                   str(int(verbose)), '/'.join(map(str, part)), *names], env=env, stdout=f, stderr=subprocess.STDOUT).returncode
        took = time.monotonic() - start
        with open(log, encoding='utf-8', errors='replace') as f:
            printed = f.read()
        try:
            with open(result) as f:
                counts = json.load(f)
        except (OSError, ValueError):
            counts = None
        if counts and code and not (counts['failures'] or counts['errors']):
            counts = None   # it ran its tests and then died
        return counts, printed, took
    finally:
        shutil.rmtree(own, ignore_errors=True)


def main(argv):
    parser = argparse.ArgumentParser(description='Run the guard tests, several files at once.')
    parser.add_argument('names', nargs='*', help='a file (route), a class (Route) or a test (Route.test_x)')
    parser.add_argument('-j', '--jobs', type=int, default=JOBS, help=f'files at once (default {JOBS})')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    picked = pick(args.names)
    total, bad, start = dict.fromkeys(COUNTS, 0), set(), time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max(1, args.jobs)) as pool:
        runs = {}
        for m, names in picked.items():
            of = 1 if names else SHARDS.get(m, 1)
            for i in range(of):
                runs[pool.submit(run_file, m, names, args.verbose, (i, of))] = m, f'{m} {i + 1}/{of}' if of > 1 else m
        for done in concurrent.futures.as_completed(runs):
            (module, label), (counts, printed, took) = runs[done], done.result()
            if counts is None:
                said = 'crashed before it finished'
            else:
                for key in COUNTS:
                    total[key] += counts[key]
                said = (f'{counts["run"]} run, {counts["failures"]} failed, {counts["errors"]} errors, '
                        f'{counts["skipped"]} skipped' if counts['run'] else 'ran no tests')
            failed = not counts or not counts['run'] or counts['failures'] or counts['errors']
            if failed:
                bad.add(module)
            if failed or args.verbose:
                print(printed.rstrip())
            print(f'{"FAIL" if failed else "ok  "} {label:24} {said}  ({took:.1f}s)', flush=True)
    print(f'\nTotal: {total["run"]} run, {total["failures"]} failed, {total["errors"]} errors, {total["skipped"]} skipped, '
          f'{time.monotonic() - start:.1f}s wall ({len(picked)} files, {args.jobs} at once)')
    print(f'FAILED: {", ".join(sorted(bad))}' if bad or not picked else 'OK')
    return 1 if bad or not picked else 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['--child']:
        module, out, verbose, part, *names = sys.argv[2:]
        sys.exit(child(module, out, verbose == '1', tuple(map(int, part.split('/'))), names))
    sys.exit(main(sys.argv[1:]))

# Test files say `from tests import ...`. Not when run: testkit changes the environment and the runner must not.
from testkit import *  # noqa: E402,F401,F403
