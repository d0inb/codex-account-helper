"""Desktop mode must start/reuse a service without opening or closing a browser."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import helper


class DesktopLaunchTests(unittest.TestCase):
    def test_repeat_ensure_only_reads_the_existing_service(self):
        with tempfile.TemporaryDirectory() as folder:
            store = helper.Store(Path(folder))
            with mock.patch.object(helper, 'local_request', return_value={}) as request, \
                    mock.patch.object(helper.subprocess, 'Popen') as spawn, \
                    mock.patch.object(helper.os, 'startfile', create=True) as open_browser:
                for _ in range(2):
                    helper.ensure_service(store)
                self.assertEqual(request.call_args_list, [mock.call(store, '/api/accounts')] * 2)
                spawn.assert_not_called()
                open_browser.assert_not_called()

    def test_offline_ensure_only_starts_local_server(self):
        with tempfile.TemporaryDirectory() as folder:
            store = helper.Store(Path(folder))
            with mock.patch.object(helper, 'local_request', side_effect=[OSError(), {}]), \
                    mock.patch.object(helper.subprocess, 'Popen') as spawn, \
                    mock.patch.object(helper.os, 'startfile', create=True) as open_browser, \
                    mock.patch.object(helper.time, 'sleep'):
                helper.ensure_service(store)
                spawn.assert_called_once()
                self.assertEqual(spawn.call_args.args[0][2:], ['--serve', '--data-dir', str(store.root)])
                open_browser.assert_not_called()

    def test_web_fallback_remains_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            store = helper.Store(Path(folder))
            with mock.patch.object(helper, 'ensure_service') as ensure, \
                    mock.patch.object(helper.os, 'startfile', create=True) as open_browser, \
                    mock.patch('webbrowser.open') as portable_browser:
                helper.launch(store)
                ensure.assert_called_once_with(store)
                self.assertEqual(open_browser.call_count + portable_browser.call_count, 1)
