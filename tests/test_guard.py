"""Tests for the hook that stops unreadable messages. Made-up data only."""
import json, os, subprocess, sys, time, unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'hooks')); sys.path.insert(0, str(Path(__file__).parent))
import guard
import check_handoffs as c
from test_check import Case as Base, token


class Guard(Base):
    def ask(self, text, to='north', tool='collaborationspawn_agent', call='call-1', agent=None, log=None, session='s1'):
        given = {'message': text, ('task_name' if 'spawn' in tool else 'target'): to}
        return guard.decide(dict(tool_name=tool, tool_input=given, tool_use_id=call, agent_id=agent, transcript_path=log, cwd=str(self.project), session_id=session))

    def reason(self, answer):
        out = answer['hookSpecificOutput']; self.assertEqual(out['permissionDecision'], 'deny'); return out['permissionDecisionReason']

    def write(self, name, text='Check north.csv', folder='handoffs/job'):
        path = self.project / folder / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text); return f'{folder}/{name}'

    def test_long_message_is_stopped_and_told_which_file_to_write(self):
        why = self.reason(self.ask(token(500)))
        self.assertTrue(why.startswith(c.NOT_SENT)); path = why.split('\nRead ')[1].split('\n')[0]; self.assertRegex(path, r'^handoffs/\d{4}-\d{4}/main-to-north-1\.md$')
        self.assertEqual((self.project / 'handoffs' / '.gitignore').read_text(), '*\n')
        (self.project / path).parent.mkdir(parents=True); (self.project / path).write_text('Check north.csv')
        self.assertIsNone(self.ask(token(len('Read ' + path)))); entry, = c.read_index(str(self.project))
        self.assertEqual((entry['call'], entry['file'], entry['text'], entry['sender'], entry['to']), ('call-1', path, 'Check north.csv', 'main', 'north'))

    def test_short_message_without_a_file_is_stopped_too(self):
        self.reason(self.ask(token(20)))

    def test_message_longer_than_the_path_is_stopped(self):
        path = self.write('main-to-north-1.md'); why = self.reason(self.ask(token(len('Read ' + path) + 40))); self.assertIn('exactly this line', why); self.assertIn('\nRead ' + path, why)

    def test_file_for_another_agent_does_not_count(self):
        path = self.write('main-to-south-1.md'); self.reason(self.ask(token(len('Read ' + path))))

    def test_agent_names_that_end_alike_are_not_mixed_up(self):
        path = self.write('main-to-far-north-1.md'); self.reason(self.ask(token(len('Read ' + path)))); self.assertIsNone(self.ask(token(len('Read ' + path)), to='far-north'))

    def test_a_file_is_good_for_one_message_only(self):
        path = self.write('main-to-north-1.md'); size = token(len('Read ' + path)); self.assertIsNone(self.ask(size))
        why = self.reason(self.ask(size, tool='collaborationfollowup_task', to='/root/north', call='call-2')); self.assertIn('Read handoffs/job/main-to-north-2.md', why)

    def test_empty_file_does_not_count(self):
        path = self.write('main-to-north-1.md', text=' \n'); self.reason(self.ask(token(len('Read ' + path))))

    def test_plain_text_passes(self):
        self.assertIsNone(self.ask('Check north.csv')); self.assertIsNone(guard.decide(dict(tool_name='spawn_agent', tool_input=None))); self.assertFalse((self.project / 'handoffs').exists())

    def test_unknown_encryption_gives_a_warning(self):
        unknown = 'gX9_' + 'aB3-' * 40
        answer = self.ask(unknown); self.assertIn('does not know', answer['systemMessage']); self.assertNotIn('hookSpecificOutput', answer)
        for plain in ('Check north.csv', 'word ' * 60, '/Users/a1/Project/orders/north.csv' * 4, 'x' * 200): self.assertIsNone(self.ask(plain))
        rows, _ = c.check([dict(time=1, kind='message', sender='main', to='north', text=unknown)], str(self.project)); self.assertEqual(rows[0]['status'], 'not readable')

    def test_subagent_is_named_and_may_answer_at_the_end_instead(self):
        self.codex_log('child-123456', parent='root', path='/root/north'); log = next(self.codex.rglob('*child-123456.jsonl'))
        why = self.reason(self.ask(token(300), to='/root', tool='collaborationsend_message', agent='child-123456', log=str(log))); self.assertIn('/north-to-main-1.md', why); self.assertIn('final answer', why)

    def test_two_agents_that_report_at_the_same_moment_are_not_mixed_up(self):
        for name in ('north', 'south'): self.codex_log(f'child-{name}', parent='root', path=f'/root/{name}')
        paths = {n: self.write(f'{n}-to-main-1.md', f'report from {n}') for n in ('north', 'south')}
        for n in ('north', 'south'):
            self.assertIsNone(self.ask(token(len('Read ' + paths[n])), to='/root', tool='collaborationsend_message', call=n, agent=f'child-{n}', log=str(next(self.codex.rglob(f'*child-{n}.jsonl')))))
        self.assertEqual({e['sender']: e['text'] for e in c.read_index(str(self.project))}, {'north': 'report from north', 'south': 'report from south'})

    def test_a_new_job_gets_its_own_folder(self):
        path = self.write('main-to-north-1.md', folder='handoffs/old'); self.assertIsNone(self.ask(token(len('Read ' + path))))
        self.assertIn('Read handoffs/old/main-to-south-1.md', self.reason(self.ask(token(300), to='south'))); self.assertNotIn('handoffs/old', self.reason(self.ask(token(300), to='south', session='s2')))

    def test_checker_uses_the_record(self):
        # Two files whose paths have the same length, sent in the opposite order: only the record can tell them apart.
        a, b = self.write('main-to-north-1.md', 'for north'), self.write('main-to-south-1.md', 'for south'); size = token(len('Read ' + a))
        self.codex_log('root', [(1, 'spawn_agent', dict(task_name='south', message=size)), (2, 'spawn_agent', dict(task_name='north', message=size)), (3, 'spawn_agent', dict(task_name='west', message=token(400)))],
                       extra=[dict(type='response_item', timestamp='2026-01-01T00:00:00.000Z', payload=dict(type='function_call_output', call_id='root-3', output=c.NOT_SENT + ' Codex encrypts'))])
        self.codex_log('child', parent='root', path='/root/north')
        self.assertIsNone(self.ask(size, to='south', call='root-1')); self.assertIsNone(self.ask(size, to='north', call='root-2'))
        (self.project / a).write_text('changed later')
        code, out = self.run_check('--session', 'root', '--save', str(self.project / 'talk.md'))
        self.assertEqual((code, [m['file'] for m in json.loads(json.dumps(out))['messages']]) if isinstance(out, dict) else out, (0, [b, a]))
        talk = (self.project / 'talk.md').read_text(); self.assertIn('for north', talk); self.assertNotIn('changed later', talk); self.assertNotIn('west', talk)

    def test_the_hook_itself(self):
        def run(text): return subprocess.run([sys.executable, str(ROOT / 'hooks' / 'guard.py')], input=text, capture_output=True, text=True)
        call = dict(tool_name='collaborationspawn_agent', tool_input=dict(message=token(500), task_name='north'), tool_use_id='1', cwd=str(self.project), session_id='s')
        done = run(json.dumps(call)); self.assertEqual((done.returncode, json.loads(done.stdout)['hookSpecificOutput']['permissionDecision']), (0, 'deny'))
        self.assertIn('could not check', json.loads(run('not JSON').stdout)['systemMessage']); self.assertEqual(run(json.dumps(dict(call, tool_input=dict(message='plain')))).stdout, '')


del Base
if __name__ == '__main__':
    unittest.main()
