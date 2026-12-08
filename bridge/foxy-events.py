#!/usr/bin/env python3
"""Deliver explicit Firefox handoffs once, without interrupting Codex."""
import json
import re
import subprocess
import time
import uuid
from pathlib import Path

ROOT = next((p for p in Path(__file__).resolve().parents if (p / 'gdo/base/Application.py').is_file()), Path('/home/gizmore/www/pygdo')) / 'temp/mira_firefox_assist'
QUEUE = ROOT / 'foxy_notifications'
TARGET = 'mira-codex:0.0'
SGR = r'\x1b\[[0-9;:]*m'
EMPTY_COMPOSER = re.compile(
    rf'\s*(?:{SGR})*›(?:{SGR})*[ r](?:{SGR})*?\x1b\[2m(?:{SGR})*'
    rf'Ask Codex to do anything(?:{SGR}| )*'
)
BUSY = re.compile(r'^\s*•\s+Working(?:\s*\(|\s*…|\s*$)')


def composer_is_idle(snapshot):
    """Require the empty prompt on the cursor row, not in older output."""
    header, separator, screen = snapshot.partition('\n')
    if not separator or not re.fullmatch(r'\d+ \d+ [01]', header):
        return False
    x, y, in_mode = map(int, header.split())
    rows = screen.splitlines()
    # Codex renders the enabled placeholder dim only when the draft is empty.
    # The cell between the prompt glyph and textarea can retain a stray 'r'.
    return (not in_mode and x in (1, 2) and y < len(rows)
            and bool(EMPTY_COMPOSER.fullmatch(rows[y]))
            and not any(BUSY.match(re.sub(SGR, '', row)) for row in rows))


def capture_composer():
    return subprocess.run(
        ['tmux', 'display-message', '-p', '-t', TARGET,
         '#{cursor_x} #{cursor_y} #{pane_in_mode}', ';',
         'capture-pane', '-e', '-p', '-t', TARGET],
        capture_output=True, text=True, check=True).stdout


def submit_handoff(command):
    """Paste one literal input and submit once, without touching the clipboard."""
    buffer_name = f'foxy-{uuid.uuid4().hex}'
    subprocess.run(['tmux', 'load-buffer', '-b', buffer_name, '-'],
                   input=command, text=True, check=True)
    try:
        subprocess.run(['tmux', 'paste-buffer', '-pdr', '-b', buffer_name, '-t', TARGET,
                        ';', 'send-keys', '-t', TARGET, 'Enter'], check=True)
    except subprocess.SubprocessError:
        subprocess.run(['tmux', 'delete-buffer', '-b', buffer_name],
                       capture_output=True, check=False)
        raise


def deliver_once():
    if not QUEUE.is_dir():
        return
    for path in sorted(QUEUE.glob('*.json')):
        try:
            event = json.loads(path.read_text(encoding='utf-8'))
            session = str(uuid.UUID(event['sessionId']))
            if event['reason'] not in {'start', 'continue', 'message'}:
                continue
            base = json.loads((ROOT / f'{session}.json').read_text(encoding='utf-8'))
            if base.get('type') == 'session_stopped':
                path.unlink()
                continue
            if base.get('humanControl') is True:
                continue
            if not list(ROOT.glob(f'{session}.frame-*.json')):
                continue
            # Only submit at Codex's empty idle prompt. Never cancel a turn or
            # replace text that a person may already be typing.
            if not composer_is_idle(capture_composer()):
                return
            command = f'$foxy --session {session}'
            if 'message' in event:
                if not isinstance(event['message'], str):
                    continue
                command += ' --message=' + json.dumps(event['message'][:4000], ensure_ascii=True)
            submit_handoff(command)
            path.unlink()
            return
        except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.SubprocessError):
            continue


if __name__ == '__main__':
    while True:
        deliver_once()
        time.sleep(2)
