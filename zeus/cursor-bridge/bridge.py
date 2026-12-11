#!/usr/bin/env python3
"""Cursor usage native-messaging host. No browser cookies or raw API responses cross this boundary."""
import hashlib
import hmac
import fcntl
import json
import math
import os
import secrets
import struct
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ORIGIN = 'chrome-extension://jdahjkaefcnbokomojlachaamccfkimj/'
LABELS = ('Profile 2', 'Profile 3', 'Profile 4')
ROOT = Path.home() / '.hermes/profiles/zeus/cache/cursor-bridge'
MAX_INPUT = 16384
TTL = 300



def now():
    return datetime.now(timezone.utc)


def iso(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('invalid timestamp')
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('naive timestamp')
    return dt.astimezone(timezone.utc)


def root_check(root):
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError('unsafe state directory')
    root.mkdir(mode=0o700, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise ValueError('unsafe state permissions')


def load(root):
    root_check(root)
    path = root / 'state.json'
    if path.is_symlink():
        raise ValueError('unsafe state file')
    if not path.exists():
        return {'pair': {}, 'sessions': {}, 'meters': {}, 'requests': {}}
    if path.stat().st_mode & 0o077:
        raise ValueError('unsafe state permissions')
    return json.loads(path.read_text())


def save(root, state):
    root_check(root)
    fd, path = tempfile.mkstemp(prefix='.state-', dir=root)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(state, out, separators=(',', ':'))
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, root / 'state.json')
    finally:
        if os.path.exists(path):
            os.unlink(path)


def digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


@contextmanager
def locked(root):
    root_check(root)
    path = root / 'state.lock'
    if path.is_symlink():
        raise ValueError('unsafe lock')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if os.fstat(fd).st_mode & 0o077:
            raise ValueError('unsafe lock permissions')
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def issue(root, label):
    with locked(root):
        return _issue(root, label)


def _issue(root, label):
    if label not in LABELS:
        raise ValueError('invalid profile')
    state = load(root)
    code = secrets.token_urlsafe(24)
    state['pair'][label] = {'hash': digest(code), 'expires': (now().timestamp() + 600)}
    state['sessions'].pop(label, None)
    state['meters'].pop(label, None)
    state.setdefault('requests', {}).pop(label, None)
    save(root, state)
    return code

def revoke(root, label):
    if label not in LABELS:
        raise ValueError('invalid profile')
    with locked(root):
        state = load(root)
        for key in ('pair', 'sessions', 'meters', 'requests'):
            state.setdefault(key, {}).pop(label, None)
        save(root, state)

def request_refresh(root):
    with locked(root):
        state = load(root)
        generation = secrets.token_urlsafe(18)
        state['requests'] = {label: {'generation': generation} for label in LABELS}
        for label in LABELS:
            state['meters'].pop(label, None)
        save(root, state)
        return generation

def refresh_result(root, generation):
    with locked(root):
        state = load(root)
        return {label: state['meters'].get(label) if state.get('requests', {}).get(label, {}).get('done') == generation else None
                for label in LABELS}

def wait_refresh(root, timeout=45):
    if not 0 <= timeout <= 45:
        raise ValueError('timeout must be 0..45 seconds')
    generation = request_refresh(root)
    deadline = time.monotonic() + timeout
    while True:
        result = refresh_result(root, generation)
        if all(result.values()) or time.monotonic() >= deadline:
            return result
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))


def meter(body, at=None):
    at = at or now()
    if type(body) is not dict or set(body) != {'used', 'limit', 'reset', 'plan', 'collectedAt'}:
        raise ValueError('invalid meter shape')
    used, limit = body['used'], body['limit']
    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in (used, limit)) or limit <= 0:
        raise ValueError('invalid meter')
    if used > 1e12 or limit > 1e12:
        raise ValueError('meter too large')
    plan = body['plan']
    if not isinstance(plan, str) or not 1 <= len(plan) <= 40 or not all(c.isalnum() or c in '_- ' for c in plan):
        raise ValueError('invalid plan marker')
    collected = iso(body['collectedAt'])
    if abs((at - collected).total_seconds()) > 60:
        raise ValueError('invalid collection time')
    reset = body['reset']
    if reset is not None:
        end = iso(reset)
        if not at < end or (end - at).days > 400:
            raise ValueError('invalid reset')
        reset = end.isoformat().replace('+00:00', 'Z')
    return {'used': used, 'limit': limit, 'reset': reset, 'plan': plan,
            'collectedAt': collected.isoformat().replace('+00:00', 'Z')}


def handle(root, msg):
    with locked(root):
        return _handle(root, msg)


def _handle(root, msg):
    if type(msg) is not dict or set(msg) not in ({'op', 'label', 'code'}, {'op', 'label', 'session'},
            {'op', 'label', 'session', 'meter'}, {'op', 'label', 'session', 'generation', 'meter'}):
        return {'ok': False, 'error': 'invalid request'}
    label = msg.get('label')
    if label not in LABELS:
        return {'ok': False, 'error': 'invalid profile'}
    state = load(root)
    t = now().timestamp()
    if msg['op'] == 'pair' and 'code' in msg:
        code = msg['code']
        entry = state['pair'].get(label, {})
        if not isinstance(code, str) or len(code) > 128 or t > entry.get('expires', 0) or not hmac.compare_digest(digest(code), entry.get('hash', '')):
            return {'ok': False, 'error': 'pairing rejected'}
        session = secrets.token_urlsafe(32)
        state['sessions'][label] = {'hash': digest(session)}
        del state['pair'][label]
        save(root, state)
        return {'ok': True, 'session': session}
    if msg['op'] in ('meter', 'pending') and 'session' in msg:
        session = msg['session']
        entry = state['sessions'].get(label, {})
        if not isinstance(session, str) or len(session) > 128 or not hmac.compare_digest(digest(session), entry.get('hash', '')):
            return {'ok': False, 'error': 'pairing revoked'}
        request = state.setdefault('requests', {}).get(label, {})
        pending = request.get('generation') if not request.get('done') else None
        if msg['op'] == 'pending' and set(msg) == {'op', 'label', 'session'}:
            return {'ok': True, 'generation': pending}
        if msg['op'] != 'meter' or (pending and msg.get('generation') != pending) or (not pending and 'generation' in msg):
            return {'ok': False, 'error': 'generation mismatch'}
        try:
            clean = meter(msg['meter'])
        except (TypeError, ValueError, OverflowError):
            return {'ok': False, 'error': 'invalid meter'}
        state['meters'][label] = clean
        if pending:
            request['done'] = pending
        save(root, state)
        return {'ok': True}
    return {'ok': False, 'error': 'invalid request'}


def read_cache(root):
    state = load(root)
    result = {}
    for label in LABELS:
        item = state['meters'].get(label)
        if item and 0 <= (now() - iso(item['collectedAt'])).total_seconds() <= TTL:
            result[label] = item
        else:
            result[label] = None
    return result


def receive(inp):
    header = inp.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError('short header')
    length = struct.unpack('=I', header)[0]
    if length > MAX_INPUT or length < 2:
        raise ValueError('oversize input')
    raw = inp.read(length)
    if len(raw) != length:
        raise ValueError('short input')
    return json.loads(raw)


def send(out, response):
    payload = json.dumps(response, separators=(',', ':')).encode('utf-8')
    if len(payload) > 1024 * 1024:
        raise ValueError('oversize output')
    out.write(struct.pack('=I', len(payload)) + payload)
    out.flush()


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'issue':
        print(issue(ROOT, sys.argv[2]))  # local terminal only; never log/share this one-time code
        return
    if len(sys.argv) == 2 and sys.argv[1] == 'read':
        print(json.dumps(read_cache(ROOT), separators=(',', ':')))
        return
    if len(sys.argv) == 3 and sys.argv[1] == 'revoke':
        revoke(ROOT, sys.argv[2])
        print('revoked')
        return
    if len(sys.argv) in (2, 3) and sys.argv[1] == 'refresh':
        timeout = int(sys.argv[2]) if len(sys.argv) == 3 else 45
        print(json.dumps(wait_refresh(ROOT, timeout), separators=(',', ':')))
        return
    if len(sys.argv) != 2 or sys.argv[1] != ORIGIN.rstrip('/'):
        raise SystemExit(2)
    try:
        message = receive(sys.stdin.buffer)
        if message is not None:
            send(sys.stdout.buffer, handle(ROOT, message))
    except Exception:
        # stdout is *only* framed messages; never reveal request/exception details.
        send(sys.stdout.buffer, {'ok': False, 'error': 'bridge unavailable'})


if __name__ == '__main__':
    main()
