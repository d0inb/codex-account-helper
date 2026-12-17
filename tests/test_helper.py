"""All fixtures are fictitious; no existing account or browser data is read."""
import base64
import concurrent.futures
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import helper as h

SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'


class TOTPTests(unittest.TestCase):
    def test_rfc6238_all_algorithms(self):
        times = [59, 1111111109, 1111111111, 1234567890, 2000000000, 20000000000]
        expected = {
            'SHA1': ['94287082', '07081804', '14050471', '89005924', '69279037', '65353130'],
            'SHA256': ['46119246', '68084774', '67062674', '91819424', '90698825', '77737706'],
            'SHA512': ['90693936', '25091201', '99943326', '93441116', '38618901', '47863826']}
        for algorithm, length in [('SHA1', 20), ('SHA256', 32), ('SHA512', 64)]:
            secret = base64.b32encode((b'1234567890' * 7)[:length]).decode().rstrip('=')
            for timestamp, result in zip(times, expected[algorithm]):
                with self.subTest(algorithm=algorithm, timestamp=timestamp):
                    self.assertEqual(h.totp_code(secret, timestamp, 8, algorithm=algorithm), result)
                    self.assertEqual(h.totp_code(secret, timestamp, 6, algorithm=algorithm), result[-6:])

    def test_period_boundary_and_leading_zero(self):
        account = {'totp': h.parse_totp(SECRET)}
        self.assertEqual(h.code_info(account, 59.9)['remaining'], 1)
        self.assertEqual(h.code_info(account, 60)['remaining'], 30)
        self.assertNotEqual(h.code_info(account, 59.9)['code'], h.code_info(account, 60)['code'])
        self.assertEqual(h.totp_code(SECRET, 1111111109), '081804')

    def test_uri_parsing(self):
        item = h.parse_totp('otpauth://totp/Example:test?secret=' + SECRET.lower() + '&issuer=Example&algorithm=SHA256&period=60&digits=6')
        self.assertEqual(item['period'], 60)
        self.assertEqual(item['algorithm'], 'SHA256')
        self.assertEqual(item['secret'], SECRET)
        self.assertEqual(h.parse_totp(' '.join([SECRET[:8], SECRET[8:]]))['secret'], SECRET)

    def test_invalid_secrets_and_uri(self):
        for value in ['bad!', 'ABC', 'otpauth://hotp/label?secret=' + SECRET,
                      'otpauth://totp/label?secret=' + SECRET + '&digits=8',
                      'otpauth://totp/label?secret=' + SECRET + '&period=0',
                      'otpauth://totp/label?secret=' + SECRET + '&secret=' + SECRET]:
            with self.subTest(value=value[:15]), self.assertRaises(h.UserError):
                h.parse_totp(value)


class ParserTests(unittest.TestCase):
    def test_all_delimiters(self):
        for sep in ['----', '------', '|', ',', '，', '\t', ' ', '   ', ' | ']:
            with self.subTest(delimiter=repr(sep)):
                records, errors = h.parse_accounts(sep.join(['demo@example.test', 'fake-pass', SECRET]))
                self.assertFalse(errors)
                self.assertEqual(records[0]['password'], 'fake-pass')

    def test_csv_quoting_and_separator_inside_password(self):
        records, errors = h.parse_accounts('demo@example.test,"fake,pass|----\"\"x",' + SECRET)
        self.assertFalse(errors)
        self.assertEqual(records[0]['password'], 'fake,pass|----"x')
        for sep, password in [('|', 'fake,pass'), ('\t', 'fake|pass'), (' ', 'fake|pass')]:
            records, errors = h.parse_accounts(sep.join(['demo@example.test', password, SECRET]))
            self.assertFalse(errors)
            self.assertEqual(records[0]['password'], password)

    def test_headers_blank_comments_uri_and_error_line(self):
        text = '\ufeff邮箱,密码,2FA密钥\n\n# comment\ndemo@example.test|fake-pass|otpauth://totp/E?secret=' + SECRET
        records, errors = h.parse_accounts(text)
        self.assertEqual(len(records), 1)
        self.assertFalse(errors)
        records, errors = h.parse_accounts('invalid\n\ninvalid2')
        self.assertEqual([x['line'] for x in errors], [1, 3])
        self.assertNotIn('invalid2', json.dumps(errors))

    def test_authorization_url_exact_and_allowlist(self):
        value = 'https://auth.openai.com/oauth/authorize?state=a%2Bb&redirect_uri=http%3A%2F%2Flocalhost%3A1455%2Fauth%2Fcallback'
        self.assertEqual(h.validate_url(value), value)
        self.assertEqual(h.validate_url(''), h.DEFAULT_URL)
        for url in ['http://auth.openai.com', 'https://auth.openai.com.evil.test',
                    'https://evil.test/?next=https://auth.openai.com',
                    'https://auth.openai.com@evil.test', 'file:///etc/passwd',
                    'https://auth.openai.com:8443/', 'https://auth.openai.com/\n']:
            if url.endswith('\n'):
                url = url.replace('/\n', '/\npath')
            with self.subTest(url=url), self.assertRaises(h.UserError):
                h.validate_url(url)


class StoreTests(unittest.TestCase):
    def setUp(self):
        work = h.APP_DIR / 'work'
        work.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='selftest-', dir=work)
        self.addCleanup(self.temp.cleanup)
        self.store = h.Store(Path(self.temp.name))

    def import_two(self):
        return self.store.import_text('one@example.test|fake-one|' + SECRET + '\ntwo@example.test|fake-two|' + SECRET)

    def test_atomic_import_and_duplicates(self):
        result = self.store.import_text('one@example.test|fake-one|' + SECRET + '\ninvalid')
        self.assertTrue(result['errors'])
        self.assertEqual(self.store.summary(), [])
        self.assertEqual(self.import_two()['imported'], 2)
        result = self.store.import_text('ONE@example.test|replacement|' + SECRET)
        self.assertEqual(result['duplicates'], 1)
        self.assertEqual([a['label'] for a in self.store.summary()], ['Codex-01', 'Codex-02'])
        self.assertEqual(self.store.read()['accounts'][0]['password'], 'fake-one')
        self.assertEqual(h.Store(Path(self.temp.name)).summary(), self.store.summary())

    def test_notes_status_and_safe_summary(self):
        self.import_two()
        account = self.store.summary()[0]
        self.assertEqual(set(account), {'id', 'label', 'email', 'note', 'status'})
        self.store.update(account['id'], '<script>not-executed</script>', '正常')
        self.assertEqual(self.store.get_account(account['id'])['status'], '正常')
        with self.assertRaises(h.UserError):
            self.store.update(account['id'], '', 'unknown')

    def test_concurrent_imports_unique_sequence(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda i: self.store.import_text(f'demo{i}@example.test|fake|{SECRET}'), range(15)))
        self.assertEqual(sum(x['imported'] for x in results), 15)
        self.assertEqual(sorted(a['number'] for a in self.store.read()['accounts']), list(range(1, 16)))

    def test_profile_and_extension_binding_isolation(self):
        self.import_two()
        one, two = self.store.read()['accounts']
        self.assertNotEqual(self.store.token_for(one['id']), self.store.token_for(two['id']))
        self.assertEqual(self.store.extension_account(self.store.token_for(one['id']))['label'], 'Codex-01')
        with mock.patch.object(h, 'discover_browsers', return_value={'edge': 'C:/fake/msedge.exe'}):
            cmd1, _, ext1, profile1 = self.store.browser_command(one, '')
            cmd2, _, ext2, profile2 = self.store.browser_command(two, '')
        self.assertNotEqual(profile1, profile2)
        self.assertNotEqual(ext1, ext2)
        self.assertIn('--proxy-server=http://127.0.0.1:65532', cmd1)
        self.assertIn('--user-data-dir=' + str(profile1), cmd1)
        self.assertIn('--load-extension=' + str(ext1), cmd1)
        self.assertNotIn(one['password'], (ext1 / 'config.js').read_text())
        self.assertNotIn(SECRET, (ext1 / 'config.js').read_text())
        self.assertEqual(cmd2[-1], h.DEFAULT_URL)

    def test_broken_data_not_overwritten(self):
        self.store.path.write_text('{broken', encoding='utf-8')
        with self.assertRaises(h.UserError):
            h.Store(Path(self.temp.name))
        self.assertEqual(self.store.path.read_text(), '{broken')

    def test_proxy_missing_blocks_launch(self):
        self.import_two()
        with mock.patch.object(h, 'proxy_ready', return_value=False), mock.patch.object(h.subprocess, 'Popen') as process:
            with self.assertRaises(h.UserError):
                self.store.launch_browser(self.store.summary()[0]['id'])
            process.assert_not_called()

    def test_remove_preserves_backup_cookies_and_other_accounts(self):
        self.import_two()
        first, second = self.store.read()['accounts']
        token = self.store.token_for(first['id'])
        profile = self.store.root / 'profiles' / first['label']
        profile.mkdir(parents=True)
        cookie = profile / 'fixture-cookie'
        cookie.write_bytes(b'fictional-cookie')
        extension = self.store.prepare_extension(first)
        result = self.store.remove(first['id'])
        self.assertTrue(result['ok'])
        self.assertEqual(self.store.read()['accounts'], [second])
        self.assertEqual(h.Store(self.store.root).summary(), self.store.summary())
        self.assertIsNone(self.store.extension_account(token))
        self.assertEqual(cookie.read_bytes(), b'fictional-cookie')
        self.assertTrue(extension.exists())
        backups = list((self.store.root / 'backups').glob('removed-*.json'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding='utf-8'))['account'], first)
        self.store.import_text('one@example.test|fake-new|' + SECRET)
        new = self.store.read()['accounts'][-1]
        self.assertEqual(new['label'], 'Codex-03')
        self.assertNotEqual(new['id'], first['id'])
        self.assertIsNone(self.store.extension_account(token))

    def test_remove_missing_or_backup_failure_leaves_accounts_intact(self):
        self.import_two()
        original = self.store.path.read_bytes()
        with self.assertRaises(h.UserError):
            self.store.remove('missing')
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertFalse((self.store.root / 'backups').exists())
        with mock.patch.object(h, 'atomic_json', side_effect=OSError('fixture disk failure')):
            with self.assertRaises(OSError):
                self.store.remove(self.store.summary()[0]['id'])
        self.assertEqual(self.store.path.read_bytes(), original)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        StoreTests.setUp(self)
        StoreTests.import_two(self)
        self.server = h.LocalServer(('127.0.0.1', 0), h.Handler)
        self.store.port = self.server.server_port
        self.server.store = self.store
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, token=None, origin=None, method='GET', data=None, host=None):
        headers = {}
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        if origin:
            headers['Origin'] = origin
        if host:
            headers['Host'] = host
        if data is not None:
            headers['Content-Type'] = 'application/json'
        conn = http.client.HTTPConnection('127.0.0.1', self.store.port, timeout=2)
        conn.request(method, path, body=json.dumps(data) if data is not None else None, headers=headers)
        response = conn.getresponse()
        body = response.read().decode()
        result = response.status, dict(response.getheaders()), body
        conn.close()
        return result

    def test_http_access_boundaries(self):
        token = self.store.state['admin_token']
        self.assertEqual(self.server.server_address[0], '127.0.0.1')
        self.assertEqual(self.request('/api/accounts')[0], 401)
        self.assertEqual(self.request('/api/accounts', token, 'https://evil.test')[0], 401)
        self.assertEqual(self.request('/api/accounts', token, host='evil.test')[0], 403)
        status, headers, body = self.request('/api/accounts', token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertNotIn('fake-one', body)
        self.assertNotIn(SECRET, body)
        for path in ['/accounts.json', '/.local-state.json', '/../accounts.json', '/profiles/Codex-01/Cookies']:
            self.assertEqual(self.request(path, token)[0], 404)
        self.assertEqual(self.request('/api/import', method='POST', data={'text': 'bad'})[0], 403)

    def test_extension_scope_and_credentials(self):
        account = self.store.read()['accounts'][0]
        token = self.store.token_for(account['id'])
        origin = 'chrome-extension://' + 'a' * 32
        self.assertEqual(self.request('/api/accounts', token, origin)[0], 401)
        status, headers, body = self.request('/ext/status?account=other', token, origin)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['label'], 'Codex-01')
        self.assertEqual(headers['Access-Control-Allow-Origin'], origin)
        self.assertNotIn('password', body)
        self.assertNotIn(SECRET, body)
        self.assertEqual(json.loads(self.request('/ext/password', token, origin)[2])['value'], 'fake-one')
        self.assertEqual(self.request('/ext/password', token, 'https://evil.test')[0], 403)
        self.assertEqual(self.request('/ext/password', 'wrong', origin)[0], 401)
        self.assertEqual(self.request('/ext/status', origin='https://evil.test', method='OPTIONS')[0], 403)

    def test_http_safe_mutations_and_copy(self):
        token = self.store.state['admin_token']
        account = self.store.summary()[0]
        status, _, body = self.request('/api/copy', token, method='POST', data={'id': account['id'], 'field': 'password'})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['value'], 'fake-one')
        status, _, _ = self.request('/api/update', token, method='POST', data={'id': account['id'], 'note': 'test', 'status': '正常'})
        self.assertEqual(status, 200)
        self.assertEqual(self.store.get_account(account['id'])['note'], 'test')

    def test_chatgpt_and_oauth_launches_are_separate(self):
        import urllib.parse
        account_id = self.store.summary()[0]['id']
        token = self.store.state['admin_token']
        inner = 'https://auth.openai.com/oauth/authorize?state=fixture&code_challenge=fixture'
        oauth = 'https://chatgpt.com/codex/desktop-auth?authorize_url=' + urllib.parse.quote(inner, safe='')
        with mock.patch.object(h, 'discover_browsers', return_value={'edge': 'C:/fake/msedge.exe'}), \
                mock.patch.object(h, 'proxy_ready', return_value=True), \
                mock.patch.object(h.subprocess, 'Popen') as process:
            status, _, _ = self.request('/api/open', token, method='POST', data={'id': account_id, 'url': oauth})
            self.assertEqual(status, 200)
            home_command = process.call_args.args[0]
            self.assertEqual(home_command[-1], 'https://chatgpt.com/')
            status, _, _ = self.request('/api/authorize', token, method='POST', data={'id': account_id, 'url': ''})
            self.assertEqual(status, 400)
            self.assertEqual(process.call_count, 1)
            status, _, _ = self.request('/api/authorize', token, method='POST', data={'id': account_id, 'url': oauth})
            self.assertEqual(status, 200)
            oauth_command = process.call_args.args[0]
            self.assertEqual(oauth_command[-1], oauth)
            self.assertEqual(home_command[:-1], oauth_command[:-1])

    def test_on_demand_code_reads_only_selected_account(self):
        token = self.store.state['admin_token']
        doc = self.store.read()
        selected = doc['accounts'][0]
        doc['accounts'][1]['totp']['algorithm'] = 'INVALID_TEST_ALGORITHM'
        self.store.write(doc)
        status, _, body = self.request('/api/code', token, method='POST', data={'id': selected['id']})
        result = json.loads(body)
        self.assertEqual(status, 200)
        self.assertRegex(result['code'], r'^\d{6}$')
        self.assertGreater(result['expires_at'], result['server_time'])
        self.assertNotIn('secret', body)
        self.assertNotIn('password', body)
        self.assertEqual(self.request('/api/code', method='POST', data={'id': selected['id']})[0], 403)
        self.assertEqual(self.request('/api/code', token, method='POST', data={'id': 'missing'})[0], 400)

    def test_http_remove_permissions_and_extension_revocation(self):
        first, second = self.store.read()['accounts']
        admin = self.store.state['admin_token']
        token = self.store.token_for(first['id'])
        second_token = self.store.token_for(second['id'])
        data = {'id': first['id']}
        original = self.store.path.read_bytes()
        self.assertEqual(self.request('/api/remove', method='POST', data=data)[0], 403)
        self.assertEqual(self.request('/api/remove', token, method='POST', data=data)[0], 403)
        self.assertEqual(self.request('/api/remove', admin, 'https://evil.test', method='POST', data=data)[0], 403)
        self.assertEqual(self.store.path.read_bytes(), original)
        status, _, body = self.request('/api/remove', admin, method='POST', data=data)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['ok'])
        self.assertNotIn(first['password'], body)
        self.assertNotIn(SECRET, body)
        self.assertEqual(self.request('/ext/password', token)[0], 401)
        self.assertEqual(self.request('/ext/code', token)[0], 401)
        self.assertEqual(self.request('/ext/status', second_token)[0], 200)
        self.assertEqual(self.request('/api/remove', admin, method='POST', data=data)[0], 400)
        self.assertEqual(self.store.read()['accounts'], [second])


if __name__ == '__main__':
    unittest.main()
