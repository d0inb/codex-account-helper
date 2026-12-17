"""Check a clean installation and the loopback client's redirect policy."""
import http.server
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import helper


class CleanStartTests(unittest.TestCase):
    def test_first_start_is_empty_and_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            store = helper.Store(data)
            self.assertEqual(store.summary(), [])
            self.assertTrue((data / 'settings.json').is_file())
            self.assertTrue((data / '.local-state.json').is_file())
            self.assertEqual(store.read()['next_sequence'], 1)
            self.assertFalse((data / 'profiles').exists())

    def test_local_management_request_refuses_redirects(self):
        visited = []

        class LocalRedirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                visited.append(self.path)
                self.send_response(302 if self.path == '/first' else 200)
                self.send_header('Location', '/second')
                self.end_headers()
                self.wfile.write(b'{}')

            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as folder, \
                http.server.HTTPServer(('127.0.0.1', 0), LocalRedirect) as server:
            store = helper.Store(Path(folder))
            store.port = server.server_port
            thread = threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True)
            thread.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    helper.local_request(store, '/first')
                self.assertEqual(caught.exception.code, 302)
                caught.exception.close()
                self.assertEqual(visited, ['/first'])
            finally:
                server.shutdown()
                thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
