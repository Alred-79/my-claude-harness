#!/usr/bin/env python3
"""Plan usage, read from `claude -p /usage` (a local command: no model call, no cost)."""
import datetime, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(HERE, 'state')
CACHE = os.path.join(STATE, 'usage.json')
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


def claude_bin():
    return shutil.which('claude') or os.path.expanduser('~/.local/bin/claude')


def reset_epoch(text, now=None):
    """'resets Dec 12 at 11pm (America/New_York)' or 'resets Jan 5, 2027 at 5am (America/New_York)' -> epoch seconds, or None
    if it is no date. The printed zone wins; else machine-local. A printed year wins; else the one that is nearest to now."""
    m = re.search(r'resets (\w{3}) (\d+)(?:,? (\d{4}))? at (\d+)(?::(\d+))?\s*([ap]m)', text)
    if not m or m.group(1) not in MONTHS:
        return None
    now = now or datetime.datetime.now()
    hour = int(m.group(4)) % 12 + (12 if m.group(6) == 'pm' else 0)
    printed, zone = re.match(r'\s*\(([^)]+)\)', text[m.end():]), None
    if printed:
        try:
            import zoneinfo  # Python 3.9+
            zone = zoneinfo.ZoneInfo(printed.group(1))
        except Exception:
            pass  # unknown zone name: keep machine-local
    found = []
    for year in [int(m.group(3))] if m.group(3) else (now.year - 1, now.year, now.year + 1):
        try:
            found.append(datetime.datetime(year, MONTHS.index(m.group(1)) + 1, int(m.group(2)), hour, int(m.group(5) or 0),
                                           tzinfo=zone).timestamp())
        except (ValueError, OverflowError, OSError):
            pass  # no such date in that year
    return min(found, key=lambda when: abs(when - now.timestamp()), default=None)


def parse(text):
    out = {}
    for key, pattern in (('session', r'Current session:.*'), ('week', r'Current week \(all models\):.*')):
        line = re.search(pattern, text)
        pct = line and re.search(r'(\d+(?:\.\d+)?)% used', line.group(0))
        if pct:
            out[key] = {'pct': float(pct.group(1)), 'resets_at': reset_epoch(line.group(0))}
    return out


UNREADABLE = 'usage could not be read, so the job waits and the next run tries again'
LOGGED_OUT = 'Claude is logged out, so the job waits until you log in again (claude auth login)'
PROBLEM = ''   # why the last refresh() gave None, in words for a person


def logged_in():
    """From `claude auth status` (local, no model call): True or False, or None if it gave no answer."""
    try:
        done = subprocess.run([claude_bin(), 'auth', 'status'], capture_output=True, text=True, timeout=30, cwd=STATE)
        return bool(json.loads(done.stdout)['loggedIn'])
    except Exception:
        return None


def refresh(timeout=60):
    """Probe usage. {} means the account has no plan windows (API key); None means unknown, and PROBLEM says why."""
    global PROBLEM
    PROBLEM = UNREADABLE
    env = dict(os.environ, CLAUDE_GUARD_PROBE='1')
    try:
        raw = subprocess.run(
            [claude_bin(), '-p', '/usage', '--no-session-persistence', '--strict-mcp-config', '--output-format', 'json'],
            capture_output=True, text=True, timeout=timeout, env=env, cwd=STATE).stdout
        result = json.loads(raw)['result']
        data = parse(result)
    except Exception as e:
        print(f'usage probe failed: {e}', file=sys.stderr)
        return None
    # Accounts billed per token get a cost summary instead of usage windows.
    no_plan = re.search(r'(?m)^(Total|Estimated) cost:', result) and 'your subscription' not in result
    if not data and not no_plan:
        return None
    if not data:   # no windows means pay-per-token, but a logged-out account looks just the same
        login = logged_in()
        if not login:
            PROBLEM = LOGGED_OUT if login is False else UNREADABLE
            return None
    PROBLEM = ''
    data['at'] = time.time()
    tmp = f'{CACHE}.{os.getpid()}'
    with open(tmp, 'w') as f:
        json.dump(data, f)
    os.replace(tmp, CACHE)
    remember(data)
    return data


def remember(data, keep=2400):
    """Keep the last 40 minutes of 5-hour percentages, so burst.py can see how fast the window is going."""
    if not data.get('session'):
        return
    path = os.path.join(STATE, 'history.json')
    seen = [s for s in history() if data['at'] - s['at'] < keep]
    seen.append({'at': data['at'], 'pct': data['session']['pct'], 'end': data['session']['resets_at'] or 0})
    with open(f'{path}.{os.getpid()}', 'w') as f:
        json.dump(seen, f)
    os.replace(f'{path}.{os.getpid()}', path)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_window(value):
    return isinstance(value, dict) and number(value.get('pct')) and (not value.get('resets_at') or number(value['resets_at']))


def history():
    """The readings that remember() kept, without any of the wrong shape."""
    try:
        with open(os.path.join(STATE, 'history.json')) as f:
            seen = json.load(f)
    except (OSError, ValueError):
        return []
    return [s for s in seen if isinstance(s, dict) and all(number(s.get(k)) for k in ('at', 'pct', 'end'))] if isinstance(seen, list) else []


def cached():
    """The last reading, or None if there is none or it has the wrong shape. If only a part is wrong, the sound windows
    count as an old reading: a probe replaces it, and until then they still hold the guards."""
    try:
        with open(CACHE) as f:
            data = json.load(f)
        odd = {key for key in ('session', 'week') if key in data and not is_window(data[key])}
        if not odd and number(data.get('at', 0)):
            return data
        left = {key: data[key] for key in ('session', 'week') if key in data and key not in odd}
        return dict(left, at=0) if left else None
    except Exception:
        return None


def percent(data, key):
    """Current percentage, treating a window whose reset time has passed as empty."""
    window = (data or {}).get(key) or {}
    if window.get('resets_at') and window['resets_at'] <= time.time():
        return 0.0
    return window.get('pct', 0.0)


def refresh_in_background(max_age=120):
    """Start one detached probe if the cache is older than max_age seconds."""
    data = cached()
    if data and time.time() - data.get('at', 0) < max_age:
        return
    lock = os.path.join(STATE, 'probe.lock')
    try:
        if time.time() - os.path.getmtime(lock) < 60:
            return
    except OSError:
        pass
    open(lock, 'w').close()
    subprocess.Popen([sys.executable, os.path.abspath(__file__)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


if __name__ == '__main__':
    os.makedirs(STATE, exist_ok=True)
    print(json.dumps(refresh()))
