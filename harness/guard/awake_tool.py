#!/usr/bin/env python3
"""The async PostToolUse and PostToolUseFailure hook of keep awake (docs/specs/keep-awake.md R9). No hook runs when the
user answers a permission prompt or a question, so the end of a tool call is the first sign that the turn goes on.

It runs after every tool call. While a young hold is there it only reads one folder, so it imports nothing else up here.
Without one it lets awake.py look, at most about once in LEAST seconds. It does not read its input and prints nothing."""
import os, sys, time

RENEW = 120   # seconds after which a hold is replaced at the next look
LEAST = 10    # seconds from one look to the next while the Mac may not be held


def held(top):
    """Whether a hold younger than RENEW runs. A pid that another process took over passes too, but only until the file is
    RENEW old."""
    try:
        for name in os.listdir(top):
            if name.isdigit() and time.time() - os.path.getmtime(os.path.join(top, name)) < RENEW:
                os.kill(int(name), 0)
                return True
    except OSError:   # no folder, or the hold is gone: look
        pass
    return False


def main():
    top = os.path.join(os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state'),
                       'awake')
    if sys.platform != 'darwin' or held(top):
        return
    import fcntl
    os.makedirs(top, exist_ok=True)
    looked = os.path.join(top, 'looked')
    with open(os.path.join(top, 'next'), 'w') as turn:
        try:
            fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:   # another one is about to look, and that look will see this tool's chat too
            return
        try:
            since = time.time() - os.path.getmtime(looked)
        except OSError:
            since = LEAST
        if 0 <= since < LEAST:
            time.sleep(LEAST - since)
            if held(top):
                return
        import awake

        def looking():
            """The look starts now. A tool that ends from here on may need one of its own."""
            with open(looked, 'w'):
                pass
            fcntl.flock(turn, fcntl.LOCK_UN)
        awake.check(looking=looking)


if __name__ == '__main__':
    sys.stdout = sys.stderr = open(os.devnull, 'w')
    try:
        main()
    except Exception:
        pass   # a tick or the next tool looks again
