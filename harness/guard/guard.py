#!/usr/bin/env python3
"""PreToolUse/PostToolUse hook: keep a reserve of the 5-hour and weekly limits.

Interactive sessions: at SOFT, no new subagents or workflows and a one-time wrap-up
note, and a refusal of the weekly limit queues the main chat's work (queue_refused); at HARD, a main chat stops once and queues the rest for after the reset (your next message cancels that and carries
on), and the subagents of every chat are held by pause.py until just after the reset (usage_hold).
Once the limits it was told about have reset, a chat or subagent hears so (reset_note), or once the user lifts them (carry_note).
Unattended queue runs (CLAUDE_UNATTENDED=1): wrap up at SOFT, stop at UNATTENDED_STOP.
Turn off until the 5-hour window resets: the user types /override (override()), and /override off ends it early.
By hand, for 5 hours: touch <this folder>/state/reserve-off
burst.py, called from here, stops background work that uses the window too fast.
handoff.py, called from here on PostToolUse, tells a subagent near the end of its window to hand off.
"""
import glob, json, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import burst, handoff, usage

SOFT = {'session': 90, 'week': 97}
HARD = {'session': 95, 'week': 98}
UNATTENDED_STOP = {'session': 93, 'week': 98}
LAST = {'session': 98, 'week': 98}   # while /override is on: one handoff note, and no stop (last_note)
CQ = os.path.join(usage.HERE, 'cq')
AGAIN = 'Send another message to carry on.'
QUEUE_WITH = ', and queue the rest with: '
LINE_EVERY = 600   # seconds between the usage lines that tool calls of one chat may give
LINE_FOR = 'For State now, if you write a wrap-up: '


def over(data, limits):
    """Every limit that is at its mark, in words, or None. The weekly one says when it resets, as that can be days away."""
    said = []
    for key, limit in limits.items():
        pct = usage.percent(data, key)
        if pct >= limit:
            text = f"{'5-hour' if key == 'session' else 'weekly'} usage is at {pct:.0f}%"
            if key == 'week':
                end = data[key].get('resets_at')
                text += ' and has room again after the weekly reset' + (
                    time.strftime(' (%a %Y-%m-%d %H:%M local time)', time.localtime(end)) if end else '')
            said.append(text)
    return ' and '.join(said) or None


def mark(data, name):
    window = int(((data or {}).get('session') or {}).get('resets_at') or time.time() // 18000)
    return os.path.join(usage.STATE, f'mark-{window}-{name}')


def once(data, name):
    """True the first time `name` is seen in the current 5-hour window."""
    try:
        os.close(os.open(mark(data, name), os.O_CREAT | os.O_EXCL))
        return True
    except FileExistsError:
        return False


def usage_hold(data):
    """At HARD of the 5-hour window, with the weekly limit under its HARD mark: set the /pause hold for the subagents of
    every chat until just after the reset, once per window (docs/specs/usage-hold.md). True when the hold applies, so a
    subagent is held at its next call instead of stopped. After /unpause the window does not set it again, and its
    subagents go on. An error sets nothing and gives False, so the stop stands, and the next call tries again."""
    if usage.percent(data, 'session') < HARD['session'] or usage.percent(data, 'week') >= HARD['week']:
        return False
    try:
        if not once(data, 'usage-hold'):
            return True
        import pause
        stands = pause.hold_for_usage((data.get('session') or {}).get('resets_at'))   # which hold, read under its lock
        if stands:
            if stands == 'user':   # the user's hold stood and no usage flag was written: keep the mark unspent
                os.remove(mark(data, 'usage-hold'))
            return True
    except Exception as e:
        print(f'usage guard: {e}', file=sys.stderr)
    try:
        os.remove(mark(data, 'usage-hold'))
    except OSError:
        pass
    return False


UNATTENDED_WRAP = ('. Keep the reserve: start no new work. Note what is done and what is left, hand off the way your '
                   'task says, and stop. The queue carries on after the reset.')


def wake_time(data):
    """When the main chat's wake-up is due, in words: 3 minutes after the 5-hour reset, if that time is known."""
    end = (data.get('session') or {}).get('resets_at')
    if not end:
        return 'a few minutes after the 5-hour reset'
    return time.strftime('%Y-%m-%d %H:%M local time', time.localtime(end + 180)) + ' (just after the 5-hour reset)'


def wake_wrap(hook, data, unattended, head, queue):
    """What a main chat that may wake itself is told, or None. Both the 90% note and a refused agent start give it."""
    if unattended or hook.get('agent_id') or usage.percent(data, 'week') >= SOFT['week'] or burst.unattended():   # ps last
        return None   # the weekly limit under its mark leaves the 5-hour one as the reason
    return (f"{head}. If this chat has unfinished work, set one one-shot wake-up here with CronCreate (unless you already set one) for "
            f"{wake_time(data)} instead of queueing that work. Its prompt should say what to "
            f"carry on with, and that an `auto-` queue job on this chat is read-only, so use its result and do the rest "
            f"in this chat. Queue anything else with: {queue}")


def decide(hook, data, unattended):
    event = hook.get('hook_event_name')
    who = f"{hook.get('session_id', 'x')}-{hook.get('agent_id', 'main')}"
    soft = over(data, SOFT)
    if not soft:
        return None
    head = (f"{soft}. Keep the reserve: start no new work. Finish the current step, write a short handoff "
            f"note (a file with `handoff` in its name: done, next step, file paths; the main chat's tool limit is lifted, so "
            f"it writes the note itself)")
    queue = f"{CQ} add <name> --cwd <dir> --then '<instructions that point at the note>'"
    wrap = head + QUEUE_WITH + queue
    if unattended:
        wrap = soft + UNATTENDED_WRAP
    if event == 'PreToolUse':
        stop = over(data, UNATTENDED_STOP if unattended else HARD)
        if stop and not unattended and usage_hold(data) and hook.get('agent_id'):
            stop = None   # held by pause.py from its next call, with its context, rather than stopped
        if stop and (unattended or once(data, f'halt-{who}')):
            # `soft` names the week at its mark too, when the 5-hour limit is what stops the chat.
            reason = f'{soft}: stopped to keep your reserve. ' + (
                'The queue will retry after the reset.' if unattended else AGAIN)
            # continue=False alone ends the turn but still runs this call, so refuse it too.
            return {'continue': False, 'stopReason': reason, 'hookSpecificOutput': {
                'hookEventName': event, 'permissionDecision': 'deny', 'permissionDecisionReason': reason}}
        if hook.get('tool_name') in ('Agent', 'Task', 'Workflow'):
            once(data, f'refused-{who}')   # so that it hears of an /override (carry_note)
            return {'hookSpecificOutput': {'hookEventName': event, 'permissionDecision': 'deny',
                    'permissionDecisionReason': wake_wrap(hook, data, unattended, head, queue) or wrap}}
        return None
    if event == 'PostToolUse' and once(data, f'warn-{who}'):
        return {'hookSpecificOutput': {'hookEventName': event,
                                       'additionalContext': wake_wrap(hook, data, unattended, head, queue) or wrap}}
    return None


def load_cq():
    """cq as a module. It has no .py, and only a stop or a queued job is worth its import."""
    from importlib import machinery, util
    loader = machinery.SourceFileLoader('cq', CQ)
    cq = util.module_from_spec(util.spec_from_loader('cq', loader))
    loader.exec_module(cq)
    return cq


def is_report(prompt):
    """Whether a prompt is a worker reporting back, not the user."""
    return str(prompt or '').lstrip().startswith(('<task-notification', '<agent-message', '<cross-session-message',
                                                   'Another Claude session sent a message'))


# --- the reset note: a record per chat or subagent of the limits it was told about

def safe(text):
    return re.sub(r'[^A-Za-z0-9_-]', '', str(text))[:100]


def note_name(hook):
    return f"note-{safe(hook.get('session_id'))}-{safe(hook.get('agent_id') or 'main')}.json"


def read_note(name):
    """{'at': when it was first told, 'limits': {limit: when it resets}}, or {} if the record is missing or corrupt."""
    note = burst.read(name)
    try:
        numbers = [note['at'], *(end or 0 for end in note['limits'].values())]
        if note['limits'] and note['limits'].keys() <= SOFT.keys() and all(isinstance(n, (int, float)) for n in numbers):
            return note
    except (KeyError, TypeError, AttributeError):
        pass
    return {}


def has_reset(data, key, end):
    """Whether the window that was to end at `end` is over: that time has come, or the window now ends at another time."""
    now_ends = (data.get(key) or {}).get('resets_at')
    return not end or end <= time.time() or bool(now_ends) and abs(now_ends - end) > 900


def going(note, data):
    """Whether a limit in the record has not reset yet."""
    return any(not has_reset(data, key, end) for key, end in note.get('limits', {}).items())


def remember(hook, data):
    note = read_note(note_name(hook))
    if not going(note, data):
        note = {'at': time.time(), 'limits': {}}
    note['limits'].update({key: data[key].get('resets_at') for key in SOFT if usage.percent(data, key) >= SOFT[key]})
    burst.write(note_name(hook), note)


def reset_note(hook):
    """Once every limit this chat or subagent was told about has reset, or the user has lifted them with /override: the word
    to carry on, given once. Else ''."""
    name = note_name(hook)
    noted, on = os.path.exists(burst.state_file(name)), reserve_off()
    if not noted and not on:
        return ''
    if noted and hook.get('hook_event_name') == 'UserPromptSubmit':
        usage.refresh_in_background()   # a chat that uses no tools would miss an early reset
    data, note = usage.cached(), read_note(name)
    known = isinstance(data, dict) and all(isinstance(data.get(key), dict) and isinstance(data[key].get('pct'), (int, float))
                                           for key in SOFT)
    if not noted or not known or over(data, SOFT) or going(note, data):
        return carry_note(hook, data, note) if on else ''
    if burst.unattended():
        return ''
    try:
        # Hooks run in parallel, and the one that renames it speaks. (Removals at the same moment can all succeed on macOS.)
        claimed = burst.state_file(f'{name}.{os.getpid()}')
        os.rename(burst.state_file(name), claimed)
        os.remove(claimed)
    except OSError:
        return ''
    names = [{'session': '5-hour', 'week': 'weekly'}[key] for key in SOFT if key in note.get('limits', {})]
    which = f"{' and '.join(names) or 'usage'} {'limits have' if len(names) > 1 else 'limit has'} reset"
    return f'The {which}, so the earlier usage note no longer applies.' + queued_words(hook, note)


def carry_note(hook, data, note):
    """While /override is on: the word to carry on for whoever was told to wait in this window, given once, or ''. A main chat
    takes back its queued work with it. A queued run keeps no note, so the marks count too."""
    who = f"{hook.get('session_id', 'x')}-{hook.get('agent_id') or 'main'}"
    told = os.path.exists(burst.state_file(note_name(hook))) or any(
        os.path.exists(mark(data, f'{kind}-{who}')) for kind in ('warn', 'halt', 'refused', 'burst'))
    if not told or not once(data, f'carry-{who}'):   # the mark is the claim, as hooks run in parallel
        return ''
    burst.remove(note_name(hook))
    text = 'The user lifted the usage guards with /override, so the earlier usage note no longer applies.'
    if hook.get('agent_id') or burst.unattended():
        return text + ' Carry on with the unfinished work.'
    text += ' If you set a wake-up for the unfinished work, delete it with CronDelete, so that the work does not run twice.'
    return ' '.join(filter(None, (text, user_back(hook)))) + queued_words(hook, note)


def queued_words(hook, note):
    """The end of both notes: to carry on, and what the queue did or still holds of this chat's work since `note`."""
    left, ran = [], []
    try:
        cq = load_cq()
        with cq.changing(wait=2):
            mine = cq.own_jobs(hook.get('session_id'), command=None)
        left = [job['name'] for job in mine if job['status'] == 'waiting']
        # It took up the work if it started since the first usage note. One the user has not heard of yet counts too.
        ran = [f"The job {job['name']} took up the unfinished work of this chat and "
               + ('is running now. Its result will be' if job['status'] == 'running' else f"ended as {job['status']}. Its result is")
               + f" in {cq.path(job['name'], 'result.txt')}." for job in mine
               if job.get('auto') and job['status'] not in ('waiting', 'cancelled')
               and (job.get('told') != job['status'] or job.get('started', 0) >= note.get('at', time.time()))]
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
    text = (f" {' '.join(ran)} Do not repeat that work. Carry on only with what it does not cover." if ran
            else ' Carry on with the unfinished work.')
    if left:
        text += (f" Still queued from this chat, and left alone: {', '.join(left)}. Do not do that work twice: leave it to the "
                 'queue, or ask the user.')
    return text


def last_note(hook):
    """While /override is on: at LAST a main chat is told once in a window to write a handoff note and carry on, as the limit
    itself may end it soon. Else ''."""
    if hook.get('agent_id') or os.environ.get('CLAUDE_UNATTENDED') or not reserve_off():
        return ''
    data = usage.cached()
    full = over(data, LAST)
    if not full or not once(data, f"last-{hook.get('session_id', 'x')}") or burst.unattended():   # ps last
        return ''
    return (f'{full}. The /override of the user is on, so no guard stops you, but the limit itself may. Write a short handoff note '
            'now (a file with `handoff` in its name: done, next step, file paths; you can write it yourself), then carry on with '
            'the work. Do not wait and do not queue it.')


# --- the chats that /override cannot reach

def open_chats():
    """{session: (name, status)} of the chats open now, from the file Claude Code keeps for each."""
    root, found = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'), {}
    for path in glob.glob(os.path.join(root, 'sessions', '*.json')):
        try:
            with open(path) as f:
                chat = json.load(f)
            os.kill(chat['pid'], 0)   # a chat that crashed leaves its file
            sid = str(chat['sessionId'])
            name = chat.get('name') or os.path.basename(str(chat.get('cwd') or '')) or sid[:8]
            found[sid] = (' '.join(str(name).split())[:40], chat.get('status'))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            continue
    return found


def with_agents():
    """The sessions that have subagents running. Their reports wake the chat."""
    return {safe(agent['sid']) for agent in burst.subagents()}


def waiting_chats(but=None):
    """One sentence that names the open chats that were told to wait and that nothing wakes, or ''. A busy chat hears to carry
    on at its next tool call. `but` is the session that is being told now."""
    data, agents = usage.cached() or {}, with_agents()
    names = [name for sid, (name, status) in open_chats().items()
             if sid != but and status != 'busy' and safe(sid) not in agents
             and (going(read_note(note_name({'session_id': sid})), data) or os.path.exists(mark(data, f'refused-{sid}-main')))
             and not os.path.exists(mark(data, f'carry-{sid}-main'))]
    return (f'Told to wait before, and cannot be woken, so send a message there to carry on: {", ".join(sorted(names))}.'
            if names else '')


def slow_note(hook):
    """slowburn.note, imported here as it is wanted after a tool call only."""
    import slowburn
    return slowburn.note(hook)


# --- the usage line: for State now in a wrap-up

def usage_note(hook):
    """The usage line, as a note for the main chat, or ''. A prompt or the Stop request always gets it; a tool call only if
    this chat heard none in the last 10 minutes. A line the chat was already shown last time is skipped. Not for a subagent,
    a queued run or a headless run."""
    if hook.get('agent_id') or os.environ.get('CLAUDE_UNATTENDED'):
        return ''
    name = f"line-{safe(hook.get('session_id'))}.json"
    last = burst.read(name)
    last = last if isinstance(last, dict) else {}
    if hook.get('hook_event_name') == 'PostToolUse':
        at = last.get('at')
        if isinstance(at, (int, float)) and 0 <= time.time() - at < LINE_EVERY:
            return ''
    line = burst.usage_line()
    if not line or line == last.get('line'):
        return ''
    for old in os.listdir(usage.STATE):   # chats that ended
        if old.startswith(('line-', 'slow-')):
            try:
                if time.time() - os.path.getmtime(burst.state_file(old)) > 7 * 86400:
                    burst.remove(old)
            except OSError:   # gone between listdir and getmtime
                pass
    last['at'] = time.time()
    burst.write(name, last)   # also for a headless run, so that it does not look at `ps` again at once
    if burst.unattended():   # ps last
        return ''
    burst.write(name, dict(last, line=line))   # only a line that is shown
    return LINE_FOR + line


# --- the queue: the rest of a stopped chat's work

def auto_prefix(session):
    return f'auto-{safe(session)[:8]}-'


def chat_folder(transcript, tail):
    """The folder a chat works in, for a job that its subagent's stop queues: the subagent's own may be a worktree that is
    soon gone. None if it is not known."""
    project = os.environ.get('CLAUDE_PROJECT_DIR')
    if project and os.path.isdir(project):
        return project
    try:
        lines = tail(transcript, 1 << 20).split('\n')
    except (OSError, ValueError):
        return None
    for line in reversed(lines):
        try:
            entry = json.loads(line)
            if not entry.get('isSidechain') and os.path.isdir(entry['cwd']):
                return entry['cwd']
        except (ValueError, AttributeError, KeyError, TypeError):
            continue   # cut off, or no message
    return None


def queue_job(hook, data):
    """The queued job for what the chat leaves unfinished, made now unless one waits already."""
    session, transcript = hook['session_id'], hook['transcript_path']
    # A subagent's work belongs to its chat. Hooks should name the chat's transcript, but do not rely on it.
    head, own, _ = transcript.partition(f'{os.sep}{session}{os.sep}subagents{os.sep}')
    if own:
        transcript = f'{head}{os.sep}{session}.jsonl'
    told = [read_note(n) for n in os.listdir(usage.STATE) if n.startswith(f'note-{safe(session)}-') and n.endswith('.json')]
    since = min((note['at'] for note in told if going(note, data)), default=time.time())
    cq = load_cq()
    cwd = hook.get('agent_id') and chat_folder(transcript, cq.tail) or hook.get('cwd')
    return cq.add_auto(auto_prefix(session) + time.strftime('%m%d-%H%M%S'), session, transcript, cwd, since)


def queue_refused(hook, data, reason):
    """The weekly limit refused an agent start of a main chat, and the reset can be days away: queue the chat's work now,
    and give the refusal with the job in place of the queue command. If that fails, `reason` stands as it is."""
    try:
        job = queue_job(hook, data)
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
        return reason
    once(data, f"warn-{hook.get('session_id', 'x')}-main")   # the note would tell the chat to queue the same work again
    return name_job(reason, job)


def name_job(reason, job):
    """`reason` with the job that has the chat's work in place of the queue command."""
    head, _, queue = reason.partition(QUEUE_WITH)
    if not job.get('auto'):
        return (f"{head}. Only the job {job['name']}, which this chat added, is queued, and it starts after the weekly reset. "
                f'Queue anything else with: {queue}')
    return (f"{head}. The rest of this chat's work is queued as {job['name']}, a read-only run that starts after the weekly "
            'reset, so do not queue that work again. A message from the user here cancels that job.')


def queue_rest(hook, data):
    """Queue what the stopped chat leaves unfinished, and say so for the stop message."""
    try:
        job = queue_job(hook, data)
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
        return f'The unfinished work was not queued. {AGAIN}'
    reset = 'after the weekly reset' if usage.percent(data, 'week') >= SOFT['week'] else 'after the reset'
    if not job.get('auto'):
        return (f"Only the job {job['name']}, which this chat added, is queued: it starts {reset}, and anything else left "
                f'unfinished is not queued. {AGAIN[:-1]} here; the job stays queued.')
    return (f"The unfinished work is queued as {job['name']} and starts {reset}, as a read-only run. Sending a message "
            'here cancels that job and carries on in this chat.')


def user_back(hook):
    """The user writes in a chat: its auto-jobs leave the queue, and it hears what they did. Costs a folder listing if
    it has none."""
    session = hook.get('session_id')
    queue = os.environ.get('CLAUDE_GUARD_QUEUE') or os.path.join(usage.HERE, 'queue')
    names = [n for n in (os.listdir(queue) if os.path.isdir(queue) else []) if n.startswith(auto_prefix(session))]
    if not names:
        return ''
    try:
        cq = load_cq()
        names = [job['name'] for job in cq.untold(session)]
        return ' '.join(cq.user_is_back(session)) if names and not burst.unattended() else ''
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
        return f"The queue did not answer, so this chat's queued work ({', '.join(names)}) may still run. Tell the user."


def prompted(hook):
    """UserPromptSubmit, from route.py: what the chat should hear about its queued work and a reset."""
    said = []
    for part in ((reset_note,) if is_report(hook.get('prompt')) else (user_back, reset_note)) + (usage_note,):
        try:
            said.append(part(hook))
        except Exception as e:
            print(f'usage guard: {e}', file=sys.stderr)
    return add_context(None, 'UserPromptSubmit', ' '.join(s for s in said if s))


def add_context(out, event, text):
    """The hook output `out` with `text` added for the model."""
    if not text:
        return out
    out = out or {'hookSpecificOutput': {'hookEventName': event}}
    said = out['hookSpecificOutput'].get('additionalContext')
    out['hookSpecificOutput']['additionalContext'] = f'{said} {text}' if said else text
    return out


def handoff_note(out, hook):
    """`out` with the note that tells a subagent near its window to hand off, said once (handoff.py). Fails open."""
    try:
        return add_context(out, 'PostToolUse', handoff.note(hook))
    except Exception as e:
        print(f'handoff note: {e}', file=sys.stderr)
        return out


def main():
    if os.environ.get('CLAUDE_GUARD_PROBE'):
        return
    hook = json.load(sys.stdin)
    os.makedirs(usage.STATE, exist_ok=True)
    usage.refresh_in_background()
    unattended = bool(os.environ.get('CLAUDE_UNATTENDED'))
    out = reserve(hook, unattended)
    if not out:   # one answer per call, and gate() hands over each notice only once
        try:
            out = burst.gate(hook, once)
        except Exception as e:
            print(f'burst guard: {e}', file=sys.stderr)
        if hook.get('hook_event_name') == 'PostToolUse' and hook.get('agent_id'):   # queued runs' workers too
            out = handoff_note(out, hook)
        if hook.get('hook_event_name') == 'PostToolUse':
            for part in (reset_note, last_note, usage_note, slow_note):
                try:
                    out = add_context(out, 'PostToolUse', part(hook))
                except Exception as e:
                    print(f'usage guard: {e}', file=sys.stderr)
    if out:
        print(json.dumps(out))


def reserve_off():
    return bool(burst.lifted())


def override(hook):
    """UserPromptSubmit, from route.py: /override from the user lifts the reserve, the stop, the weekly guard and burst.py's
    block on fast use until the 5-hour window resets, and /override off ends that. The line for the user, or None for any
    other message."""
    if not burst.user_typed(hook, 'override'):
        return None
    first = hook['prompt'].split()[1:2]
    if first and re.fullmatch(r'off\W*', first[0], re.I):
        return override_off()
    data, now = usage.cached(), time.time()
    try:
        os.makedirs(usage.STATE, exist_ok=True)
        burst.write('reserve-off', {'at': now, 'until': burst.window_end(data)})   # first, so no check pauses the runs again
        end = burst.lifted()
    except OSError:
        end = None
    if not end:
        return 'The override could not be set, so every usage guard still holds.'
    try:
        with burst.locked(burst.LOCK_WAIT):
            burst.resume()
    except Exception as e:   # the lift stands, and the next check resumes them
        print(f'usage guard: {e}', file=sys.stderr)
    waiting = ''
    try:
        import pause
        pause.release(state=usage.STATE, wait=True)   # the usage hold on the subagents; a /pause by the user stays
        agents = with_agents()
        woken = [sid for sid in open_chats() if safe(sid) in agents]
        if woken:   # their agents wake them and they do the work, so the queue must not
            load_cq().give_back(woken)
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
    try:
        waiting = waiting_chats(but=hook.get('session_id'))
    except Exception as e:
        print(f'usage guard: {e}', file=sys.stderr)
    known = ((data or {}).get('session') or {}).get('resets_at') or 0
    at = time.strftime('%H:%M', time.localtime(end))
    when = f'resets at {at}' if known > now else f'resets, at {at} at the latest'
    return (f'Override on: the 5-hour reserve, the hard stop, the weekly guard and the block on fast usage are lifted for all '
            f'chats, their agents and queued jobs until the 5-hour window {when}. The agent limits stay. /override off ends it early.'
            + (f' {waiting}' if waiting else ''))


def override_off():
    """End the override. Chats that were warned or stopped in this window before can be warned and stopped again, and their
    agents held again."""
    was_on = reserve_off()
    burst.remove('reserve-off')
    if reserve_off():
        return 'The override could not be ended: its file cannot be removed.'
    if not was_on:
        return 'The override was not on. The usage guards hold as usual.'
    for name in os.listdir(usage.STATE):
        if re.match(r'mark-\d+-(?:(?:halt|warn|carry|refused|burst)-|usage-hold$)', name):
            burst.remove(name)
    return 'Override off: the usage guards are back for every chat, agent and queued job.'


def reserve(hook, unattended):
    if reserve_off():
        return None
    data = usage.cached()
    out = decide(hook, data, unattended)
    if out and reserve_off():   # typed while this looked
        return None
    try:   # whatever fails from here on, the answer above stands
        if not out or unattended or burst.unattended():
            return out
        try:
            remember(hook, data)
        except Exception as e:
            print(f'usage guard: {e}', file=sys.stderr)
        if out.get('continue') is False:
            reason = out['stopReason'].replace(AGAIN, queue_rest(hook, data))
            out['stopReason'] = out['hookSpecificOutput']['permissionDecisionReason'] = reason
        elif (hook.get('hook_event_name') == 'PreToolUse' and not hook.get('agent_id')
              and usage.percent(data, 'week') >= SOFT['week']):
            said = out['hookSpecificOutput']
            said['permissionDecisionReason'] = queue_refused(hook, data, said['permissionDecisionReason'])
        elif (hook.get('hook_event_name') == 'PostToolUse' and not hook.get('agent_id')
              and usage.percent(data, 'week') >= SOFT['week']):   # in a new window the work may be queued since the last one
            cq = load_cq()
            with cq.changing(wait=2):
                mine = cq.own_jobs(hook.get('session_id'), auto=True, status='waiting')
            if mine:
                said = out['hookSpecificOutput']
                said['additionalContext'] = name_job(said['additionalContext'], mine[0])
    except (Exception, SystemExit) as e:
        print(f'usage guard: {e}', file=sys.stderr)
    return out


if __name__ == '__main__':
    try:
        main()
    except Exception as e:  # never break a session because the guard failed
        print(f'usage guard: {e}', file=sys.stderr)
