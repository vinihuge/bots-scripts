import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('cursor_bridge', HERE / 'bridge.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'state'

    def tearDown(self):
        self.tmp.cleanup()

    def sample(self):
        return {'used': 25, 'limit': 100, 'reset': (b.now() + timedelta(days=3)).isoformat(),
                'plan': 'Pro', 'collectedAt': b.now().isoformat()}

    def test_pair_and_meter_three_isolated_profiles(self):
        codes = {label: b.issue(self.root, label) for label in b.LABELS}
        sessions = {}
        for label in b.LABELS:
            self.assertFalse(b.handle(self.root, {'op': 'pair', 'label': label, 'code': codes['Profile 2'] if label != 'Profile 2' else 'wrong'})['ok'])
            result = b.handle(self.root, {'op': 'pair', 'label': label, 'code': codes[label]})
            self.assertTrue(result['ok'])
            sessions[label] = result['session']
            self.assertFalse(b.handle(self.root, {'op': 'pair', 'label': label, 'code': codes[label]})['ok'])
        for label in b.LABELS:
            wrong = next(x for x in b.LABELS if x != label)
            self.assertFalse(b.handle(self.root, {'op': 'meter', 'label': wrong, 'session': sessions[label], 'meter': self.sample()})['ok'])
            self.assertTrue(b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label], 'meter': self.sample()})['ok'])
        cache = b.read_cache(self.root)
        self.assertEqual(set(cache), set(b.LABELS))
        self.assertTrue(all(cache[x]['used'] == 25 for x in b.LABELS))
        raw = (self.root / 'state.json').read_text()
        self.assertNotIn(codes['Profile 2'], raw)
        self.assertNotIn(sessions['Profile 2'], raw)
        self.assertEqual((self.root / 'state.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)

    def test_reissue_revokes_session_and_old_meter(self):
        code = b.issue(self.root, 'Profile 2')
        session = b.handle(self.root, {'op': 'pair', 'label': 'Profile 2', 'code': code})['session']
        b.handle(self.root, {'op': 'meter', 'label': 'Profile 2', 'session': session, 'meter': self.sample()})
        b.issue(self.root, 'Profile 2')
        self.assertIsNone(b.read_cache(self.root)['Profile 2'])
        self.assertFalse(b.handle(self.root, {'op': 'meter', 'label': 'Profile 2', 'session': session, 'meter': self.sample()})['ok'])

    def test_durable_pairing_revoke_and_repair(self):
        label = 'Profile 2'
        session = b.handle(self.root, {'op': 'pair', 'label': label, 'code': b.issue(self.root, label)})['session']
        state = b.load(self.root)
        self.assertNotIn('expires', state['sessions'][label])
        self.assertTrue(b.handle(self.root, {'op': 'meter', 'label': label, 'session': session, 'meter': self.sample()})['ok'])
        b.revoke(self.root, label)
        self.assertIsNone(b.read_cache(self.root)[label])
        self.assertFalse(b.handle(self.root, {'op': 'meter', 'label': label, 'session': session, 'meter': self.sample()})['ok'])
        replacement = b.handle(self.root, {'op': 'pair', 'label': label, 'code': b.issue(self.root, label)})['session']
        self.assertTrue(b.handle(self.root, {'op': 'meter', 'label': label, 'session': replacement, 'meter': self.sample()})['ok'])

    def test_refresh_generation_rejects_old_meter_and_waits_for_each_label(self):
        sessions = {label: b.handle(self.root, {'op': 'pair', 'label': label, 'code': b.issue(self.root, label)})['session'] for label in b.LABELS}
        for label in b.LABELS:
            b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label], 'meter': self.sample()})
        generation = b.request_refresh(self.root)
        self.assertTrue(all(value is None for value in b.refresh_result(self.root, generation).values()))
        label = 'Profile 2'
        pending = b.handle(self.root, {'op': 'pending', 'label': label, 'session': sessions[label]})
        self.assertEqual(pending['generation'], generation)
        self.assertFalse(b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label], 'generation': 'old', 'meter': self.sample()})['ok'])
        self.assertFalse(b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label], 'meter': self.sample()})['ok'])
        self.assertTrue(b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label], 'generation': generation, 'meter': self.sample()})['ok'])
        self.assertEqual(b.refresh_result(self.root, generation)[label]['used'], 25)
        self.assertIsNone(b.refresh_result(self.root, generation)['Profile 3'])
        self.assertFalse(b.handle(self.root, {'op': 'pending', 'label': label, 'session': sessions['Profile 3']})['ok'])

    def test_refresh_cli_no_chrome_returns_null_and_clears_cache(self):
        env = {**os.environ, 'HOME': self.tmp.name}
        script = str(HERE / 'bridge.py')
        data = json.loads(subprocess.check_output([sys.executable, script, 'refresh', '0'], env=env, timeout=3))
        self.assertEqual(data, {label: None for label in b.LABELS})
        with self.assertRaises(ValueError): b.wait_refresh(self.root, 46)

    def test_wait_refresh_completes_when_all_profiles_reply(self):
        sessions = {label: b.handle(self.root, {'op': 'pair', 'label': label, 'code': b.issue(self.root, label)})['session'] for label in b.LABELS}
        output = []
        thread = threading.Thread(target=lambda: output.append(b.wait_refresh(self.root, 3)))
        thread.start()
        for _ in range(100):
            state = b.load(self.root)
            if state.get('requests'):
                break
            time.sleep(.01)
        for label in b.LABELS:
            generation = b.handle(self.root, {'op': 'pending', 'label': label, 'session': sessions[label]})['generation']
            self.assertTrue(b.handle(self.root, {'op': 'meter', 'label': label, 'session': sessions[label],
                                                 'generation': generation, 'meter': self.sample()})['ok'])
        thread.join(4)
        self.assertFalse(thread.is_alive())
        self.assertEqual(set(output[0]), set(b.LABELS))
        self.assertTrue(all(v['collectedAt'] for v in output[0].values()))

    def test_reject_extraneous_fields_and_bad_numbers(self):
        item = self.sample()
        for key, value in [('email', 'someone@example.com'), ('cookie', 'SECRET'), ('accessToken', 'SECRET')]:
            dirty = dict(item, **{key: value})
            with self.assertRaises(ValueError): b.meter(dirty)
        for used in (float('nan'), float('inf'), -1, '25', True):
            with self.assertRaises(ValueError): b.meter(dict(item, used=used))
        with self.assertRaises(ValueError): b.meter(dict(item, reset='2020-01-01T00:00:00Z'))
        with self.assertRaises(ValueError): b.meter(dict(item, collectedAt='2020-01-01T00:00:00Z'))

    def test_expired_cache_is_not_reported(self):
        b.load(self.root)
        state = {'pair': {}, 'sessions': {}, 'meters': {'Profile 2': dict(self.sample(), collectedAt=(b.now() - timedelta(minutes=6)).isoformat())}}
        b.save(self.root, state)
        self.assertIsNone(b.read_cache(self.root)['Profile 2'])

    def test_protocol_native_byte_order_and_size(self):
        msg = {'op': 'pair', 'label': 'Profile 2', 'code': 'a'}
        raw = json.dumps(msg).encode()
        self.assertEqual(b.receive(io.BytesIO(struct.pack('=I', len(raw)) + raw)), msg)
        out = io.BytesIO()
        b.send(out, {'ok': True})
        data = out.getvalue()
        self.assertEqual(struct.unpack('=I', data[:4])[0], len(data) - 4)
        with self.assertRaises(ValueError): b.receive(io.BytesIO(struct.pack('=I', b.MAX_INPUT + 1)))
        with self.assertRaises(ValueError): b.receive(io.BytesIO(struct.pack('=I', 10) + b'{}'))

    def test_subprocess_stdout_only_framed_error(self):
        raw = json.dumps({'op': 'invalid'}).encode()
        proc = subprocess.run([sys.executable, str(HERE / 'bridge.py'), b.ORIGIN.rstrip('/')],
                              input=struct.pack('=I', len(raw)) + raw, capture_output=True,
                              timeout=3, env={**os.environ, 'HOME': self.tmp.name})
        self.assertEqual(proc.returncode, 0)
        size = struct.unpack('=I', proc.stdout[:4])[0]
        self.assertEqual(len(proc.stdout), size + 4)
        self.assertFalse(json.loads(proc.stdout[4:])['ok'])
        self.assertEqual(proc.stderr, b'')

    def test_subprocess_pair_meter_read_end_to_end(self):
        env = {**os.environ, 'HOME': self.tmp.name}
        script = str(HERE / 'bridge.py')
        code = subprocess.check_output([sys.executable, script, 'issue', 'Profile 3'], env=env, timeout=3).decode().strip()

        def native(message):
            raw = json.dumps(message).encode()
            proc = subprocess.run([sys.executable, script, b.ORIGIN.rstrip('/')],
                                  input=struct.pack('=I', len(raw)) + raw,
                                  capture_output=True, env=env, timeout=3, check=True)
            size = struct.unpack('=I', proc.stdout[:4])[0]
            self.assertEqual(len(proc.stdout), size + 4)
            self.assertEqual(proc.stderr, b'')
            return json.loads(proc.stdout[4:])

        session = native({'op': 'pair', 'label': 'Profile 3', 'code': code})['session']
        self.assertTrue(native({'op': 'meter', 'label': 'Profile 3', 'session': session, 'meter': self.sample()})['ok'])
        data = json.loads(subprocess.check_output([sys.executable, script, 'read'], env=env, timeout=3))
        self.assertIsNone(data['Profile 2'])
        self.assertEqual(data['Profile 3']['plan'], 'Pro')
        self.assertIsNone(data['Profile 4'])

    def test_manifests_pinned_and_narrow(self):
        extension = json.loads((HERE / 'extension/manifest.json').read_text())
        host = json.loads((HERE / 'local.cursor_usage_meter.json').read_text())
        self.assertEqual(host['allowed_origins'], [b.ORIGIN])
        self.assertEqual(extension['host_permissions'], ['https://cursor.com/*'])
        self.assertNotIn('cookies', extension['permissions'])
        self.assertEqual(extension['background']['service_worker'], 'worker.js')
        self.assertTrue(Path(host['path']).is_absolute())
        self.assertEqual(host['type'], 'stdio')


if __name__ == '__main__':
    unittest.main()
