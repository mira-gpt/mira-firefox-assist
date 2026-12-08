import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

FILE = Path(__file__).resolve().parents[1] / 'bridge' / 'foxy-events.py'
spec = importlib.util.spec_from_file_location('foxy_events', FILE)
events = importlib.util.module_from_spec(spec)
spec.loader.exec_module(events)
PROMPT = '\x1b[1m›\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m'
ARTIFACT_PROMPT = '\x1b[1m›\x1b[0mr\x1b[2m\x1b[48;2;71;71;75mAsk Codex to do anything\x1b[0m'


class HandoffTest(unittest.TestCase):
    def test_only_the_empty_composer_at_the_cursor_is_accepted(self):
        cases = {
            f'2 1 0\nprevious output\n{PROMPT}\n': True,
            f'2 0 0\n{ARTIFACT_PROMPT}\n': True,
            f'2 1 0\n{PROMPT}\n›rAsk Codex to do anything\n': False,
            f'3 0 0\n{PROMPT}\n': False,
            f'2 0 1\n{PROMPT}\n': False,
            f'2 1 0\n\x1b[1m• Working (2s)\x1b[0m\n{PROMPT}\n': False,
            f'2 1 0\n• Working…\n{PROMPT}\n': False,
            f'2 1 0\n{PROMPT}\nShell prompt\n': False,
            f'{PROMPT}\n': False,
        }
        for snapshot, expected in cases.items():
            with self.subTest(snapshot=snapshot):
                self.assertEqual(expected, events.composer_is_idle(snapshot))

    def test_user_message_is_escaped_and_kept_with_its_notification(self):
        session = '11111111-1111-4111-8111-111111111111'
        message = 'Hi "Mira"\n$other — hello'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = root / 'foxy_notifications'
            queue.mkdir()
            notice = queue / 'event.json'
            notice.write_text(json.dumps({'sessionId': session, 'reason': 'message', 'message': message}))
            (root / f'{session}.json').write_text(json.dumps({'type': 'user_note'}))
            (root / f'{session}.frame-0.json').write_text('{}')
            with patch.object(events, 'ROOT', root), patch.object(events, 'QUEUE', queue), patch.object(events.subprocess, 'run') as run, patch.object(events.time, 'sleep'):
                run.return_value.stdout = f'2 0 0\n{PROMPT}'
                events.deliver_once()
                command = run.call_args_list[1].kwargs['input']
                self.assertEqual(command, f'$foxy --session {session} --message=' + json.dumps(message, ensure_ascii=True))
                self.assertNotIn('\n', command)
                self.assertFalse(notice.exists())

    def test_only_delivers_once_when_idle_and_not_paused(self):
        session = '11111111-1111-4111-8111-111111111111'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = root / 'foxy_notifications'
            queue.mkdir()
            notice = queue / 'event.json'
            notice.write_text(json.dumps({'sessionId': session, 'reason': 'start'}))
            base = root / f'{session}.json'
            base.write_text(json.dumps({'type': 'session_started', 'humanControl': False}))
            (root / f'{session}.frame-0.json').write_text('{}')
            with patch.object(events, 'ROOT', root), patch.object(events, 'QUEUE', queue), patch.object(events.subprocess, 'run') as run, patch.object(events.time, 'sleep'):
                run.return_value.stdout = f'2 1 0\n• Working (2s)\n{PROMPT}'
                events.deliver_once()
                self.assertTrue(notice.exists())
                self.assertEqual(run.call_count, 1)
                run.reset_mock()
                base.write_text(json.dumps({'type': 'control_state', 'humanControl': True}))
                events.deliver_once()
                self.assertTrue(notice.exists())
                run.assert_not_called()
                base.write_text(json.dumps({'type': 'control_state', 'humanControl': False}))
                run.return_value.stdout = f'2 0 0\n{PROMPT}'
                events.deliver_once()
                self.assertFalse(notice.exists())
                self.assertEqual(3, run.call_count)
                load, paste = run.call_args_list[1:]
                buffer_name = load.args[0][3]
                self.assertTrue(buffer_name.startswith('foxy-'))
                self.assertEqual(['tmux', 'load-buffer', '-b', buffer_name, '-'], load.args[0])
                self.assertEqual(f'$foxy --session {session}', load.kwargs['input'])
                self.assertEqual(['tmux', 'paste-buffer', '-pdr', '-b', buffer_name, '-t', events.TARGET,
                                  ';', 'send-keys', '-t', events.TARGET, 'Enter'], paste.args[0])
                run.reset_mock()
                events.deliver_once()
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
