import hashlib
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import cursor_usage as c


class CursorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'Local State').write_text(json.dumps({'profile': {'info_cache': {
            profile: {'name': name} for profile, name in c.PROFILES
        }}}))
        self.secret = b'test secret only'
        for profile, _ in c.PROFILES:
            db = self.root / profile / 'Cookies'
            db.parent.mkdir()
            con = sqlite3.connect(db)
            con.executescript('CREATE TABLE meta(key TEXT,value TEXT); CREATE TABLE cookies(host_key TEXT,name TEXT,path TEXT,encrypted_value BLOB,expires_utc INTEGER,last_access_utc INTEGER);')
            con.execute("INSERT INTO meta VALUES('version','24')")
            value = hashlib.sha256(b'cursor.com').digest() + (profile + '-session').encode()
            key = hashlib.pbkdf2_hmac('sha1', self.secret, b'saltysalt', 1003, dklen=16)
            ciphertext = b'v10' + c._aes_cbc(value, key, 0)
            con.execute('INSERT INTO cookies VALUES(?,?,?,?,?,?)', ('cursor.com', c.COOKIE, '/', ciphertext, 0, 1))
            con.execute('INSERT INTO cookies VALUES(?,?,?,?,?,?)', ('evil.com', c.COOKIE, '/', ciphertext, 0, 2))
            con.commit(); con.close()

    def summary(self):
        now = datetime.now(timezone.utc)
        return {'membershipType': 'pro', 'isUnlimited': False,
                'billingCycleStart': (now - timedelta(days=2)).isoformat(),
                'billingCycleEnd': (now + timedelta(days=28)).isoformat(),
                'individualUsage': {'plan': {'enabled': True, 'used': 15, 'limit': 60,
                                              'remaining': 99, 'totalPercentUsed': 92},
                                    'onDemand': {'used': 1000}}}

    def test_three_profiles_encrypted_and_schema(self):
        for profile, who in c.PROFILES:
            ratio, reset, marker = c.read_profile(profile, who, chrome_root=self.root, secret=self.secret,
                                                   path=self.root / 'missing-store.json',
                                                   fetch=lambda token: self.summary())
            self.assertEqual(ratio, 25)
            self.assertIsNotNone(reset)
            self.assertEqual(marker, 'pro')
            self.assertEqual(c._cookie(profile, self.secret, self.root), profile + '-session')

    def test_identity_and_decryption_fail_closed(self):
        with self.assertRaisesRegex(c.CursorUnavailable, 'desconhecido'):
            c.read_profile('Profile 2', 'Support', chrome_root=self.root, secret=self.secret)
        state = self.root / 'Local State'
        state.write_text(json.dumps({'profile': {'info_cache': {'Profile 2': {'name': 'Altered'}}}}))
        with self.assertRaisesRegex(c.CursorUnavailable, 'diverge'):
            c.read_profile('Profile 2', 'Vinícius', chrome_root=self.root, secret=self.secret)
        with self.assertRaises(c.CursorUnavailable):
            c._cookie('Profile 2', b'wrong', self.root)
        broken = self.summary(); broken['individualUsage']['plan'].pop('limit')
        with self.assertRaisesRegex(c.CursorUnavailable, 'schema'):
            c.parse_summary(broken)
        broken = self.summary(); broken['membershipType'] = None
        with self.assertRaisesRegex(c.CursorUnavailable, 'identidade'):
            c.parse_summary(broken)

    def test_cycle_not_assumed(self):
        data = self.summary(); data['billingCycleEnd'] = '2020-01-01T00:00:00Z'
        self.assertIsNone(c.parse_summary(data)[1])

    def test_keychain_denied_without_secret_leak(self):
        class Proc:
            returncode = 36
            stdout = b''
        with patch.object(c.subprocess, 'run', return_value=Proc()):
            with self.assertRaisesRegex(c.CursorUnavailable, 'Keychain') as err:
                c.chrome_secret()
            self.assertNotIn('test secret', str(err.exception))

    def test_http_only_fixed_get_no_redirect_or_proxy(self):
        class Response:
            status = 200
            headers = {}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, n): return json.dumps(self_data).encode()
        self_data = self.summary()
        class Opener:
            def open(self, req, timeout):
                self_req = req
                assert self_req.get_method() == 'GET'
                assert self_req.full_url == c.URL
                assert self_req.get_header('Cookie') == c.COOKIE + '=test-session'
                return Response()
        with patch.object(c.urllib.request, 'build_opener', return_value=Opener()) as b:
            self.assertEqual(c.get_summary('test-session'), self_data)
            args = b.call_args.args
            self.assertEqual(args[0].proxies, {})
            self.assertIsInstance(args[1], c._NoRedirect)


if __name__ == '__main__':
    unittest.main()
