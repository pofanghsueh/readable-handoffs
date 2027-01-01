"""Tests with made-up logs. No real sessions, no network, no AI tool needed."""
import base64, contextlib, io, json, os, sys, tempfile, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'skills' / 'readable-handoffs' / 'scripts'))
import check_handoffs as c


def token(n, extra=26):
    """A fake encrypted message with the length Codex gives a message of n bytes."""
    body = (n + extra) // 16 * 16 + 16
    return base64.urlsafe_b64encode(b'\x80' + b'\0' * (56 + body)).decode()


def stamp(t):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t)) + '.000Z'


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.project, self.codex, self.claude = base / 'project', base / 'codex', base / 'claude'
        self.project.mkdir()
        self.now = int(time.time()) - 1000
        for key, value in (('CODEX_HOME', self.codex), ('CLAUDE_CONFIG_DIR', self.claude)):
            old = os.environ.get(key)
            os.environ[key] = str(value)
            self.addCleanup(lambda k=key, o=old: os.environ.__setitem__(k, o) if o is not None else os.environ.pop(k, None))

    def handoff(self, name, at, text='hello'):
        path = self.project / 'handoffs' / 'job-1200' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (self.now + at, self.now + at))
        return f'handoffs/job-1200/{name}'

    def codex_log(self, sid, calls=(), parent=None, path=None, copied=(), extra=()):
        folder = self.codex / 'sessions' / '2026' / '01' / '01'
        folder.mkdir(parents=True, exist_ok=True)
        head = dict(id=sid, cwd=str(self.project), agent_path=path, parent_thread_id=parent)
        rows = [dict(type='session_meta', timestamp=stamp(self.now), payload=head)]
        for n, (at, name, args) in enumerate(list(copied) + list(calls)):
            owner = parent if n < len(copied) else sid
            rows.append(dict(type='response_item', timestamp=stamp(self.now + at),
                             payload=dict(type='function_call', name=name, call_id=f'{owner}-{at}', arguments=json.dumps(args))))
        rows += extra
        (folder / f'rollout-2026-01-01T00-00-00-{sid}.jsonl').write_text('\n'.join(map(json.dumps, rows)) + '\n')

    def run_check(self, *args):
        out = io.StringIO()
        old, sys.argv = sys.argv, ['check', '--folder', str(self.project), '--json', *args]
        try:
            with contextlib.redirect_stdout(out):
                code = c.main()
        finally:
            sys.argv = old
        return code, json.loads(out.getvalue()) if out.getvalue().startswith('{') else out.getvalue()


class Size(unittest.TestCase):
    def test_measured_lengths(self):
        # message length -> token length in bytes, measured on Codex 0.173.0-alpha.4.1
        for n, raw in ((20, 105), (45, 137), (75, 169), (150, 249), (300, 393)):
            low, high = c.size_range(base64.urlsafe_b64encode(b'\x80' + b'\0' * (raw - 1)).decode())
            self.assertTrue(low <= n <= high, (n, low, high))
            self.assertLessEqual(high - low, 16)

    def test_plain_text_is_not_encrypted(self):
        self.assertFalse(c.is_encrypted('Read handoffs/a.md'))
        self.assertFalse(c.is_encrypted('gAAAA is how these tokens start'))
        self.assertTrue(c.is_encrypted(token(40)))


class Codex(Case):
    def job(self, brief_len=None, reply_len=None, brief_at=8):
        brief = self.handoff('main-to-north-1.md', brief_at)
        reply = self.handoff('north-to-main-1.md', 28)
        spawn = (10, 'spawn_agent', dict(task_name='north', message=token(brief_len or len('Read ' + brief))))
        self.codex_log('root', [spawn])
        self.codex_log('kid', [(30, 'send_message', dict(target='/root', message=token(reply_len or len('Read ' + reply))))],
                       parent='root', path='/root/north', copied=[spawn])

    def test_all_in_files(self):
        self.job()
        code, r = self.run_check()
        self.assertEqual((code, len(r['messages']), r['readable']), (0, 2, 2))
        self.assertEqual([m['file'].split('/')[-1] for m in r['messages']], ['main-to-north-1.md', 'north-to-main-1.md'])

    def test_extra_text_is_reported(self):
        self.job(brief_len=200)
        code, r = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(r['messages'][0]['status'], 'not readable')
        low, high = r['messages'][0]['bytes']
        self.assertTrue(low <= 200 <= high)
        self.assertEqual(r['unmatched_files'], ['handoffs/job-1200/main-to-north-1.md'])

    def test_message_without_file(self):
        self.codex_log('root', [(10, 'spawn_agent', dict(task_name='north', message=token(50)))])
        self.codex_log('kid', parent='root', path='/root/north')
        self.assertEqual(self.run_check()[0], 1)

    def test_file_changed_after_sending(self):
        self.job(brief_at=500)
        code, r = self.run_check()
        self.assertEqual((code, r['messages'][0]['status']), (1, 'changed later'))

    def test_one_file_does_not_cover_two_messages(self):
        path = self.handoff('main-to-north-1.md', 8)
        n = len('Read ' + path)
        self.codex_log('root', [(10, 'spawn_agent', dict(task_name='north', message=token(n))), (20, 'followup_task', dict(target='north', message=token(n)))])
        self.codex_log('kid', parent='root', path='/root/north')
        self.assertEqual([m['status'] for m in self.run_check()[1]['messages']], ['in file', 'not readable'])

    def test_same_length_names_go_to_the_right_agent(self):
        n = len('Read ' + self.handoff('main-to-south-1.md', 8))
        self.handoff('main-to-north-1.md', 8)
        self.codex_log('root', [(10 + i, 'spawn_agent', dict(task_name=a, message=token(n))) for i, a in enumerate(('north', 'south'))])
        self.codex_log('kid', parent='root', path='/root/north')
        self.assertEqual([m['file'].split('/')[-1] for m in self.run_check()[1]['messages']], ['main-to-north-1.md', 'main-to-south-1.md'])

    def test_older_version_in_plain_text(self):
        self.codex_log('root')
        said = dict(type='response_item', timestamp=stamp(self.now + 5), payload=dict(type='message', role='user', content=[dict(type='input_text', text='Check north.csv')]))
        self.codex_log('kid', parent='root', extra=[said])
        code, r = self.run_check()
        self.assertEqual((code, [m['status'] for m in r['messages']]), (0, ['readable']))

    def arrival(self, at, author, to, text=None, kind='NEW_TASK', secret=None):
        content = [dict(type='input_text', text=f'Message Type: {kind}\nTask name: {to}\nSender: {author}\nPayload:\n' + (text or ''))]
        if secret:
            content.append(dict(type='encrypted_content', encrypted_content=secret))
        return dict(type='response_item', timestamp=stamp(self.now + at),
                    payload=dict(type='agent_message', id=f'amsg-{at}', author=author, recipient=to, content=content))

    def test_messages_sent_from_a_script(self):
        task = dict(type='response_item', timestamp=stamp(self.now), payload=dict(type='message', role='user', content=[dict(type='input_text', text='Check both files')]))
        brief, reply = self.arrival(10, '/root', '/root/north', 'Check north.csv'), self.arrival(50, '/root/north', '/root', 'Total 12', 'MESSAGE')
        report = dict(type='event_msg', timestamp=stamp(self.now + 60), payload=dict(type='task_complete', turn_id='t1', last_agent_message='Done'))
        self.codex_log('root', extra=[task, reply, self.arrival(60, '/root/north', '/root', 'Done', 'FINAL_ANSWER')])
        self.codex_log('kid', parent='root', path='/root/north', extra=[task, brief, report])
        code, out = self.run_check()
        self.assertEqual((code, [(m['sender'], m['to'], m['status'], m['kind']) for m in out['messages']]),
                         (0, [('main', 'north', 'readable', 'message'), ('north', 'main', 'readable', 'message'), ('north', 'main', 'readable', 'report')]))
        target = self.project / 'talk.md'
        self.run_check('--save', str(target))
        saved = target.read_text()
        self.assertIn('main → north\n\nCheck north.csv', saved)
        self.assertNotIn('Check both files', saved)

    def test_a_message_that_was_sent_and_arrived_counts_once(self):
        twice = [(8, 'send_message', dict(target='north', message='Go on')), (20, 'send_message', dict(target='north', message='Go on'))]
        self.codex_log('root', [(5, 'spawn_agent', dict(task_name='north', message=token(300)))] + twice)
        self.codex_log('kid', parent='root', path='/root/north',
                       extra=[self.arrival(6, '/root', '/root/north', secret=token(300)), self.arrival(9, '/root', '/root/north', 'Go on'), self.arrival(21, '/root', '/root/north', 'Go on')])
        code, out = self.run_check()
        self.assertEqual((code, [m['status'] for m in out['messages']]), (1, ['not readable', 'readable', 'readable']))

    def test_broken_last_line(self):
        self.job()
        log = next(self.codex.rglob('*root.jsonl'))
        log.write_text(log.read_text() + '{"type": "respo')
        self.assertEqual(self.run_check()[0], 0)


class Claude(Case):
    def test_plain_messages(self):
        brief = self.handoff('main-to-north-1.md', 8)
        folder = self.claude / 'projects' / c.re.sub(r'[^A-Za-z0-9]', '-', str(self.project))
        (folder / 'abc' / 'subagents').mkdir(parents=True)
        use = lambda i, name, args: dict(type='assistant', timestamp=stamp(self.now + i), message=dict(content=[dict(type='tool_use', id=f't{i}', name=name, input=args)]))
        (folder / 'abc.jsonl').write_text('\n'.join(json.dumps(x) for x in (
            use(10, 'Agent', dict(description='north', prompt='Read ' + brief)),
            use(20, 'SendMessage', dict(to='north', message='And the weekday?')))))
        (folder / 'abc' / 'subagents' / 'agent-1.jsonl').write_text('')
        code, r = self.run_check()
        self.assertEqual((code, r['tool'], [m['file'] for m in r['messages']]), (0, 'Claude Code', [brief, None]))


class Reports(Case):
    def test_codex_report_and_saved_conversation(self):
        brief = self.handoff('main-to-north-1.md', 8, 'Check north.csv for me.')
        spawn = (10, 'spawn_agent', dict(task_name='north', message=token(len('Read ' + brief))))
        done = lambda turn, at, text: dict(type='event_msg', timestamp=stamp(self.now + at), payload=dict(type='task_complete', turn_id=turn, last_agent_message=text))
        self.codex_log('root', [spawn, (30, 'followup_task', dict(target='north', message=token(200)))], extra=[done('t0', 1, 'Earlier answer to the user')])
        self.codex_log('kid', parent='root', path='/root/north', copied=[spawn],
                       extra=[done('t0', 1, 'Earlier answer to the user'), done('t1', 20, 'Total is 749.40')])
        out = Path(self.tmp.name) / 'talk.md'
        code, r = self.run_check('--save', str(out))
        self.assertEqual((code, [(m['kind'], m['sender'], m['status']) for m in r['messages']]),
                         (1, [('message', 'main', 'in file'), ('report', 'north', 'readable'), ('message', 'main', 'not readable')]))
        text = out.read_text()
        self.assertIn('Check north.csv for me.', text)
        self.assertIn('Total is 749.40', text)
        self.assertIn('not available', text)
        self.assertNotIn('Earlier answer', text)
        self.assertNotIn('gAAAA', text)
        self.assertEqual(self.run_check('--save', str(out))[0], 2)
        self.assertEqual(out.read_text(), text)

    def test_claude_reports_and_names(self):
        folder = self.claude / 'projects' / c.re.sub(r'[^A-Za-z0-9]', '-', str(self.project))
        (folder / 'abc' / 'subagents').mkdir(parents=True)
        say = lambda i, *blocks: dict(type='assistant', timestamp=stamp(self.now + i), message=dict(content=list(blocks)))
        text = lambda t: dict(type='text', text=t)
        use = lambda i, name, args: dict(type='tool_use', id=i, name=name, input=args)
        (folder / 'abc.jsonl').write_text('\n'.join(map(json.dumps, (
            say(10, use('a', 'Agent', dict(description='Check north', prompt='Total?'))),
            say(30, use('b', 'SendMessage', dict(to='x1', message='Weekday?')))))))
        (folder / 'abc' / 'subagents' / 'agent-x1.jsonl').write_text('\n'.join(map(json.dumps, (
            dict(type='user', timestamp=stamp(self.now + 11), message=dict(content='Total?')),
            say(12, text('Let me look.')), say(20, text('749.40')),
            dict(type='user', timestamp=stamp(self.now + 31), message=dict(content='Weekday?')),
            say(40, text('Monday'))))))
        (folder / 'abc' / 'subagents' / 'agent-x1.meta.json').write_text(json.dumps(dict(description='Check north')))
        out = Path(self.tmp.name) / 'talk.md'
        code, r = self.run_check('--save', str(out))
        self.assertEqual((code, [(m['sender'], m['to']) for m in r['messages']]),
                         (0, [('main', 'Check north'), ('Check north', 'main')] * 2))
        self.assertTrue(all(x in out.read_text() for x in ('Total?', '749.40', 'Weekday?', 'Monday')))


class Nothing(Case):
    def test_no_job(self):
        self.assertEqual(self.run_check()[0], 2)
        self.assertEqual(self.run_check('--session', 'missing')[0], 2)


if __name__ == '__main__':
    unittest.main()
