#!/usr/bin/env python3
"""List every message between agents in one job and say whether a person can read it.

Reads local log files only. Changes nothing, sends nothing, decrypts nothing.

  check_handoffs.py                  newest job with subagents in the current folder
  check_handoffs.py --session ID     one session of Codex or Claude Code
  check_handoffs.py --save FILE      also write the whole conversation to a new file
  check_handoffs.py --json           machine-readable output

Exit code: 0 all readable, 1 something is not readable, 2 no job found.
"""
import argparse, base64, binascii, datetime, glob, json, os, re, subprocess, sys

# Codex wraps messages in a Fernet-style token: 57 bytes of framing around a body
# that is padded to a multiple of 16. Messages of known length (20 to 300 bytes,
# Codex 0.173.0-alpha.4.1) showed another 26 or 27 fixed bytes inside the body.
FRAMING, EXTRA_MIN, EXTRA_MAX = 57, 26, 27
CLOCK_SLACK = 2.0  # seconds
INDEX = '.sent.jsonl'  # in handoffs/: what the hook recorded when it let a message through
NOT_SENT = 'readable-handoffs: not sent.'  # how the hook's refusals begin
SENDING = ('spawn_agent', 'send_message', 'followup_task', 'send_input')


def is_encrypted(text):
    return isinstance(text, str) and text.startswith('gAAAA') and re.fullmatch(r'[\w-]+=*', text) is not None


def looks_scrambled(text):
    """Probably encrypted in a way this tool does not know: one long run of letters and digits without a space."""
    return (isinstance(text, str) and not is_encrypted(text) and len(text) >= 80 and re.fullmatch(r'[\w+/=-]+', text, re.ASCII) is not None
            and all(re.search(part, text) for part in ('[a-z]', '[A-Z]', '[0-9]')))


def size_range(token):
    """Smallest and largest message, in bytes, that fits an encrypted token."""
    try:
        body = len(base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))) - FRAMING
    except (binascii.Error, ValueError):
        return 0, len(token)
    return max(0, body - 16 - EXTRA_MAX), max(0, body - 1 - EXTRA_MIN)


def seconds(stamp):
    return datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()


def read_log(path):
    if path.endswith('.zst'):
        try:
            text = subprocess.run(['zstd', '-dc', path], capture_output=True, check=True).stdout.decode('utf-8', 'replace')
        except FileNotFoundError:
            sys.exit('This log is compressed. Install zstd to read it: ' + path)
    else:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass  # a line that is still being written
    return out


def read_index(folder):
    """What the hook recorded: one entry for each message, with the text of its file at that moment."""
    try:
        entries = read_log(os.path.join(folder, 'handoffs', INDEX))
    except OSError:
        return []
    return [e for e in entries if isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ('sender', 'to', 'file', 'text'))]


def first_record(path):
    if path.endswith('.zst'):
        return (read_log(path) or [{}])[0]
    with open(path, encoding='utf-8', errors='replace') as f:
        try:
            return json.loads(f.readline())
        except ValueError:
            return {}


# ---------- Codex ----------

def codex_home():
    return os.environ.get('CODEX_HOME') or os.path.expanduser('~/.codex')


def codex_logs():
    """{session id: (header, path)} for all local sessions. Reads only the first line of each."""
    out = {}
    for pattern in ('sessions/**/rollout-*.jsonl*', 'archived_sessions/rollout-*.jsonl*'):
        for path in glob.glob(os.path.join(codex_home(), pattern), recursive=True):
            head = first_record(path).get('payload') or {}
            if head.get('id'):
                out[head['id']] = (head, path)
    return out


def codex_parent(head):
    source = head.get('source')
    spawn = ((source.get('subagent') or {}) if isinstance(source, dict) else {})
    spawn = spawn.get('thread_spawn') if isinstance(spawn, dict) else None
    return head.get('parent_thread_id') or (spawn or {}).get('parent_thread_id')


def short(name):
    last = (name or '').rstrip('/').split('/')[-1]
    return 'main' if last in ('', 'root') else last


def codex_messages(logs, root):
    family, grew = {root}, True
    while grew:
        more = {i for i, (head, _) in logs.items() if codex_parent(head) in family} - family
        family |= more
        grew = bool(more)
    names = {i: short(logs[i][0].get('agent_path')) if i != root else 'main' for i in family}
    for i in family:
        if i != root and names[i] == 'main':
            names[i] = logs[i][0].get('agent_nickname') or i[-6:]
    depth = {root: 0}
    while len(depth) < len(family):
        for i in family - set(depth):
            if codex_parent(logs[i][0]) in depth:
                depth[i] = depth[codex_parent(logs[i][0])] + 1
    # A subagent's log can start with a copy of its parent's records. Reading the
    # logs from the root down and keeping the first copy gives each record its real owner.
    best, plain, arrived, refused = {}, [], {}, set()
    for i in sorted(family, key=lambda i: (depth[i], i)):
        for record in read_log(logs[i][1]):
            p = record.get('payload') or {}
            if not isinstance(p, dict) or 'timestamp' not in record:
                continue
            row = dict(time=seconds(record['timestamp']), sender=names[i], kind='message')
            if p.get('type') == 'function_call_output' and NOT_SENT in json.dumps(p.get('output')):
                refused.add(p.get('call_id'))
            if p.get('type') == 'function_call':
                try:
                    args = json.loads(p.get('arguments') or '{}')
                except ValueError:
                    continue
                text = args.get('message') if isinstance(args, dict) else None
                if not isinstance(text, str) or (p.get('name') not in SENDING and not is_encrypted(text)):
                    continue
                target = args.get('target') or args.get('task_name') or args.get('id') or '?'
                best.setdefault(p.get('call_id') or (i, row['time'], text), dict(row, call=p.get('call_id'), to=names.get(target) or short(target), text=text))
            elif p.get('type') == 'task_complete':
                text = p.get('last_agent_message') if i != root else None
                best.setdefault(p.get('turn_id') or (i, row['time']), dict(row, to=names[codex_parent(logs[i][0])] if i != root else '', text=text, kind='report'))
            elif p.get('type') == 'agent_message' and p.get('author') and p.get('recipient'):
                # What an agent received. Final answers are left out: they are the reports above.
                parts = [c for c in p.get('content') or [] if isinstance(c, dict)]
                about, _, text = ''.join(c.get('text') or '' for c in parts).partition('\nPayload:\n')
                if text.strip() and 'FINAL_ANSWER' not in about and not any(c.get('encrypted_content') for c in parts):
                    arrived.setdefault(p.get('id') or (p['author'], p['recipient'], text),
                                       dict(row, sender=short(p['author']), to=short(p['recipient']), text=text))
            elif i != root and p.get('type') == 'message' and p.get('role') == 'user':
                text = ''.join(c.get('text', '') for c in p.get('content') or [])
                if text and not text.startswith('<'):
                    plain.append(dict(row, sender='main', to=names[i], text=text))
    rows = [m for key, m in best.items() if m['text'] and key not in refused]  # the hook stopped the others
    # With `non_code_mode_only = false` agents send from inside a script, so the logs have no
    # call to read for that message, but its text is where it arrived.
    sent = [(m['sender'], m['to'], m['text'].strip()) for m in rows if m['kind'] == 'message']
    for m in arrived.values():
        same = (m['sender'], m['to'], m['text'].strip())
        if same in sent:
            sent.remove(same)
        else:
            rows.append(m)
    if not any(m['kind'] == 'message' for m in rows):
        rows += plain  # older multi-agent version: messages arrive as plain text in the subagent's own log
    return sorted(rows, key=lambda m: m['time']), len(family) - 1


# ---------- Claude Code ----------

def claude_home():
    return os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')


def claude_logs(folder=None, session=None):
    if session:
        return glob.glob(os.path.join(claude_home(), 'projects', '*', session + '.jsonl'))
    return glob.glob(os.path.join(claude_home(), 'projects', re.sub(r'[^A-Za-z0-9]', '-', folder), '*.jsonl'))


def agent_id(log):
    return os.path.basename(log)[6:-6]


def claude_messages(path):
    subs = glob.glob(os.path.join(path[:-6], 'subagents', '**', '*.jsonl'), recursive=True)
    names = {path: 'main'}
    for log in subs:
        try:
            with open(log[:-6] + '.meta.json', encoding='utf-8') as f:
                names[log] = json.load(f).get('description')
        except (OSError, ValueError):
            pass
        names[log] = names.get(log) or agent_id(log)[:8]
    by_id = {agent_id(log): names[log] for log in subs}
    messages, seen = [], set()
    for log in [path] + subs:
        last = None
        for record in read_log(log):
            content = (record.get('message') or {}).get('content') or []
            blocks = [dict(type='text', text=content)] if isinstance(content, str) else [b for b in content if isinstance(b, dict)]
            if record.get('type') == 'user' and last and any(b.get('type') == 'text' for b in blocks):
                messages.append(last)
                last = None
            if record.get('type') != 'assistant':
                continue
            row = dict(time=seconds(record['timestamp']), sender=names[log])
            for block in blocks:
                if block.get('type') == 'text' and log != path:
                    last = dict(row, to='main', text=block['text'], kind='report')
                if block.get('type') != 'tool_use' or block.get('id') in seen:
                    continue
                args = block.get('input') or {}
                text = args.get('prompt') if block.get('name') in ('Agent', 'Task') else args.get('message') if block.get('name') == 'SendMessage' else None
                if isinstance(text, str):
                    seen.add(block.get('id'))
                    to = str(args.get('to') or args.get('description') or 'subagent')
                    messages.append(dict(row, to=by_id.get(to, to), text=text, kind='message'))
        if last:
            messages.append(last)
    return sorted(messages, key=lambda m: m['time']), len(subs)


# ---------- check ----------

def handoff_files(folder):
    out = []
    for path in glob.glob(os.path.join(folder, 'handoffs', '**', '*.md'), recursive=True):
        info = os.stat(path)
        out.append(dict(path=os.path.relpath(path, folder), full=path, changed=info.st_mtime,
                        sender=os.path.basename(path).split('-to-')[0],
                        to=re.sub(r'-\d+$', '', os.path.basename(path)[:-3].split('-to-')[-1])))
    return out


def check(messages, folder):
    files, used, out = handoff_files(folder), set(), []
    index = {e['call']: e for e in read_index(folder) if e.get('call')}
    used.update(e['file'] for e in index.values())
    for m in messages:
        row = dict(time=m['time'], kind=m['kind'], sender=m['sender'], to=m['to'], file=None)
        entry = index.get(m.get('call')) if is_encrypted(m['text']) else None
        if entry and any(size_range(m['text'])[0] <= len(('Read ' + p).encode()) <= size_range(m['text'])[1] for p in (entry['file'], os.path.join(folder, entry['file']))):
            row.update(status='in file', file=entry['file'], text=entry['text'])
        elif looks_scrambled(m['text']):
            row.update(status='not readable', bytes=[0, len(m['text'])])
        elif not is_encrypted(m['text']):
            found = sorted((f for f in files if f['path'] in m['text']), key=lambda f: m['text'].index(f['path']))
            row.update(status='readable', file=found[0]['path'] if found else None)
            used.update(f['path'] for f in found[:1])
        else:
            low, high = size_range(m['text'])
            fits = [f for f in files if f['path'] not in used and f['sender'] == m['sender']
                    and any(low <= len(('Read ' + p).encode()) <= high for p in (f['path'], f['full']))]
            fits.sort(key=lambda f: (f['to'] != m['to'], f['changed'] > m['time'] + CLOCK_SLACK, abs(f['changed'] - m['time'])))
            if fits:
                f = fits[0]
                used.add(f['path'])
                late = f['changed'] > m['time'] + CLOCK_SLACK
                row.update(status='changed later' if late else 'in file', file=f['path'])
            else:
                row.update(status='not readable', bytes=[low, high])
        out.append(row)
    return out, sorted(f['path'] for f in files if f['path'] not in used)


def conversation(tool, messages, rows, folder):
    """The whole conversation as one Markdown text."""
    parts = [f'# What the agents told each other ({tool})']
    for m, r in zip(messages, rows):
        if r['status'] == 'not readable':
            text = '*Encrypted. The text is not available: about {} to {} bytes.*'.format(*r['bytes'])
        elif r.get('text'):
            text = r['text'].strip()  # as it was when the message was sent
        elif r['file'] and (is_encrypted(m['text']) or m['text'].strip() == 'Read ' + r['file']):
            with open(os.path.join(folder, r['file']), encoding='utf-8', errors='replace') as f:
                text = f.read().strip() + ('\n\n*This file was changed after it was sent.*' if r['status'] == 'changed later' else '')
        else:
            text = m['text'].strip()
        parts.append(f"## {clock(m['time'])} {m['sender']} → {m['to']}\n\n{text}")
    return '\n\n'.join(parts) + '\n'


def clock(t):
    return datetime.datetime.fromtimestamp(t).strftime('%H:%M:%S')


def newest_job(folder):
    """Newest session in this folder that used subagents, from either tool."""
    jobs, logs = [], codex_logs()
    parents = {codex_parent(head) for head, _ in logs.values()}
    for i, (head, path) in logs.items():
        if i in parents and not codex_parent(head) and os.path.realpath(head.get('cwd') or '/') == folder:
            jobs.append((os.path.getmtime(path), 'Codex', i))
    for path in claude_logs(folder):
        if glob.glob(os.path.join(path[:-6], 'subagents', '*.jsonl')):
            jobs.append((os.path.getmtime(path), 'Claude Code', path))
    return (max(jobs)[1:] if jobs else (None, None)), logs


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--session', help='session id; default: newest job in this folder')
    a.add_argument('--folder', default='.', help='project folder that holds handoffs/')
    a.add_argument('--save', metavar='FILE', help='write the whole conversation to this new file')
    a.add_argument('--json', action='store_true')
    o = a.parse_args()
    folder = os.path.realpath(o.folder)
    if o.session:
        claude, logs = claude_logs(session=o.session), {}
        if not claude:
            logs = codex_logs()
        tool, key = ('Claude Code', claude[0]) if claude else ('Codex', o.session) if o.session in logs else (None, None)
    else:
        (tool, key), logs = newest_job(folder)
    if not tool:
        print('No job with subagents found.' if not o.session else 'Session not found: ' + o.session)
        return 2
    messages, agents = codex_messages(logs, key) if tool == 'Codex' else claude_messages(key)
    rows, unmatched = check(messages, folder)
    names = {n for r in rows for n in (r['sender'],) if r['status'] == 'not readable'}
    unmatched = [p for p in unmatched if os.path.basename(p).split('-to-')[0] in names]
    bad = [r for r in rows if r['status'] in ('not readable', 'changed later')]
    if o.save:
        try:
            with open(o.save, 'x', encoding='utf-8') as f:
                f.write(conversation(tool, messages, rows, folder))
        except FileExistsError:
            print(f'{o.save} already exists. Choose another name.')
            return 2
    if o.json:
        print(json.dumps(dict(tool=tool, subagents=agents, messages=rows, readable=len(rows) - len(bad), unmatched_files=unmatched), indent=1))
        return 1 if bad else 0
    print(f'{tool}: {agents} subagents, {len(rows)} messages and reports, {len(rows) - len(bad)} readable')
    for r in rows:
        note = {'readable': 'readable' + (', text in ' + r['file'] if r['file'] else ' in the log'),
                'in file': f"encrypted, text in {r['file']}",
                'changed later': f"CHECK: {r['file']} was changed after it was sent",
                'not readable': 'NOT READABLE: about {} to {} bytes hidden'.format(*r.get('bytes', (0, 0)))}[r['status']]
        print(f"  {clock(r['time'])}  {r['sender']} -> {r['to']}: {note}")
    if o.save:
        print('Conversation saved to ' + o.save)
    if unmatched:
        print('These files fit no message. The path that was sent may be wrong:\n  ' + '\n  '.join(unmatched))
    if any(r['status'] == 'in file' for r in rows):
        print('Encrypted messages were judged by length only. Up to about 15 extra bytes per message cannot be ruled out.')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
