#!/usr/bin/env python3
"""Lets an encrypted message between Codex agents through only if its text is in a file that the user can open.

Codex runs this before an agent starts or messages another agent. The text of the message is encrypted, but its length is
not. A message passes when it is exactly as long as `Read <path>` for a new file in handoffs/ whose name says who sends it and
who gets it. Then the text of that file is recorded in handoffs/.sent.jsonl. Anything else is not sent, and the agent is told
which file to write. Messages in plain text pass, because Codex keeps them in its logs.
"""
import datetime, glob, json, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'skills', 'readable-handoffs', 'scripts'))
from check_handoffs import INDEX, NOT_SENT, first_record, is_encrypted, looks_scrambled, read_index, short, size_range


def clean(name): return re.sub(r'[^\w.-]', '_', name) or 'agent'


def sender(data):
    """The name of the agent that sends the message."""
    if not data.get('agent_id'): return 'main'
    head = first_record(data.get('transcript_path') or os.devnull).get('payload') or {}
    name = short(head.get('agent_path')) if head.get('id') == data['agent_id'] else 'main'
    return clean(name if name != 'main' else 'agent-' + data['agent_id'][-6:])


def lines(path, folder): return ['Read ' + os.path.relpath(path, folder), 'Read ' + path]


def decide(data):
    """The answer for Codex, or None to say nothing."""
    given = data.get('tool_input')
    text = given.get('message') if isinstance(given, dict) else None
    if looks_scrambled(text): return {'systemMessage': 'readable-handoffs: a message between agents looks encrypted in a way this plugin does not know, so you may not be able to read it. Look for a newer version of the plugin.'}
    if not is_encrypted(text): return None
    folder = os.path.realpath(data.get('cwd') or '.'); home = os.path.join(folder, 'handoffs')
    me, to = sender(data), clean(short(given.get('target') or given.get('task_name') or given.get('id')))
    sent = read_index(folder); used = {e['file'] for e in sent}
    # The name must say who sends it and who gets it. Two agents often report at the same moment, with paths of the same length.
    fresh = [p for p in glob.glob(os.path.join(glob.escape(home), '**', '*.md'), recursive=True)
             if os.path.relpath(p, folder) not in used and re.fullmatch(re.escape(f'{me}-to-{to}-') + r'\d+\.md', os.path.basename(p))]
    fresh.sort(key=os.path.getmtime, reverse=True)
    low, high = size_range(text)
    for path in fresh:
        if any(low <= len(line.encode()) <= high for line in lines(path, folder)):
            with open(path, encoding='utf-8', errors='replace') as f: words = f.read()
            if not words.strip(): continue
            entry = dict(call=data.get('tool_use_id'), session=data.get('session_id'), time=datetime.datetime.now(datetime.timezone.utc).isoformat(), sender=me, to=to, file=os.path.relpath(path, folder), text=words)
            with open(os.path.join(home, INDEX), 'a', encoding='utf-8') as f: f.write(json.dumps(entry, ensure_ascii=False) + '\n')
            return None
    if fresh:
        do = f'The file is there, but the message must be exactly this line and nothing else:\nRead {os.path.relpath(fresh[0], folder)}'
    else:
        os.makedirs(home, exist_ok=True)   # and keep it out of git
        if not os.path.exists(os.path.join(home, '.gitignore')):
            with open(os.path.join(home, '.gitignore'), 'w') as f: f.write('*\n')
        recent = [e for e in sent if e.get('session') == data.get('session_id')]   # stay in the folder of this job
        job = os.path.dirname(recent[-1]['file']) if recent else 'handoffs/' + datetime.datetime.now().strftime('%m%d-%H%M')
        number = 1 + max([int(re.search(r'-(\d+)\.md$', e['file'])[1]) for e in sent if e['sender'] == me and e['to'] == to and os.path.dirname(e['file']) == job] or [0])
        path = f'{job}/{me}-to-{to}-{number}.md'
        do = (f'1. Write the whole message to {path}\n2. Make this call again. The message must be exactly this line and nothing else:\nRead {path}')
        if me != 'main': do += '\nOr leave this message out and put the text in your final answer, which the user can read.'
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason':
            f'{NOT_SENT} Codex encrypts messages between agents, so the user could not read this one. Put it in a file first.\n{do}\n'
            'Do the same for every other agent, with its own name in the file name. Never put passwords or keys in these files. '
            'If you cannot write files, do the work yourself instead.'}}


if __name__ == '__main__':
    try: answer = decide(json.load(sys.stdin))
    except Exception as e: answer = {'systemMessage': f'readable-handoffs could not check a message between agents, so you may not be able to read it ({type(e).__name__}).'}
    if answer: print(json.dumps(answer))
