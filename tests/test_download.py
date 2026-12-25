import contextlib
import io
import json
from pathlib import Path
import tempfile
import traceback
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

import download_all
from fetch import FetchError, Secrets


class DownloadTests(unittest.TestCase):
    def test_missing_key(self):
        output = io.StringIO()
        with patch.dict('os.environ', {}, clear=True), patch('urllib.request.urlopen') as network, \
                contextlib.redirect_stderr(output):
            self.assertEqual(download_all.main([]), 1)
        network.assert_not_called()
        self.assertIn('DATA_GO_KR_KEY is required', output.getvalue())

    def test_http_error_never_exposes_fake_key(self):
        fake = 'TEST+ONLY/value=='
        encoded = urllib.parse.quote(fake, safe='')
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            error = urllib.error.HTTPError('https://example.invalid/?serviceKey=' + encoded,
                                          403, fake, None, None)
            with patch.dict('os.environ', {'DATA_GO_KR_KEY': encoded}, clear=True), \
                    patch.object(download_all, 'HERE', root), \
                    patch.object(download_all, 'PAGE_RETRY_WAITS', ()), \
                    patch('urllib.request.urlopen', side_effect=error) as network, \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                self.assertEqual(download_all.main([]), 1)
                # Verify traceback too, rather than relying on the CLI swallowing it.
                pages = root / 'test-pages'
                pages.mkdir()
                downloader = download_all.Downloader(pages, '20260924', Secrets(encoded))
                try:
                    downloader.get('rest_cafes', 'new', '6110000', 1)
                except FetchError as caught:
                    trace = ''.join(traceback.format_exception(caught))
                else:
                    self.fail('Expected a sanitized failure')
                self.assertEqual(network.call_count, 2)
            stored = '\n'.join(p.read_text(encoding='utf-8') for p in root.rglob('*') if p.is_file())
            for form in (fake, encoded, encoded.lower()):
                self.assertNotIn(form, output.getvalue() + trace + stored)
            self.assertNotIn('https://', output.getvalue() + trace)

    def test_flaky_page_is_retried_and_failure_does_not_cancel_others(self):
        calls = []

        def fake_get(downloader, api, mode, region, page):
            calls.append((api, mode, region, page))
            if (api, mode, region) == ('rest_cafes', 'new', '6110000'):
                if page == 2 or (page == 3 and calls.count((api, mode, region, 3)) < 2):
                    raise FetchError('flaky')
                return {'total': 1000, 'items': []}
            return {'total': 1, 'items': []}

        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict('os.environ', {'DATA_GO_KR_KEY': 'TEST'}, clear=True), \
                patch.object(download_all, 'HERE', Path(temporary)), \
                patch.object(download_all, 'PAGE_RETRY_WAITS', (0, 0)), \
                patch.object(download_all.Downloader, 'get', fake_get), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(download_all.main([]), 1)
            self.assertFalse(list(Path(temporary).rglob('DONE')))
        self.assertEqual(calls.count(('rest_cafes', 'new', '6110000', 2)), 3)
        self.assertEqual(calls.count(('rest_cafes', 'new', '6110000', 3)), 2)
        for page in range(4, 11):
            self.assertIn(('rest_cafes', 'new', '6110000', page), calls)

    def test_empty_region_stops(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict('os.environ', {'DATA_GO_KR_KEY': 'TEST'}, clear=True), \
                patch.object(download_all, 'HERE', Path(temporary)), \
                patch.object(download_all.Downloader, 'get', return_value={'total': 0, 'items': []}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(download_all.main([]), 1)
            self.assertFalse(list(Path(temporary).rglob('DONE')))

    def test_resume_and_clean_reflected_key(self):
        fake = 'TEST+ONLY/value=='
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / '20261222'
            root.mkdir()
            downloader = download_all.Downloader(root, '20260924', Secrets(fake))
            payload = {'response': {'body': {'totalCount': 1, 'items': {'item': {
                'MNG_NO': '1', 'BPLC_NM': fake,
            }}}}}
            response = unittest.mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
            with patch('urllib.request.urlopen', return_value=response) as network:
                first = downloader.get('rest_cafes', 'new', '6110000', 1)
                second = downloader.get('rest_cafes', 'new', '6110000', 1)
            self.assertEqual(first, second)
            self.assertEqual(network.call_count, 1)
            url = urllib.parse.unquote(network.call_args.args[0])
            self.assertIn('/rest_cafes_v2/info_v2?', url)
            self.assertIn('cond[OPN_ATMY_GRP_CD::EQ]=6110000_ALL', url)
            self.assertNotIn(fake, (root / 'rest_cafes_new_6110000_0001.json').read_text(encoding='utf-8'))
            self.assertEqual(json.loads((downloader.budget_root / 'calls.json').read_text())['rest_cafes'], 1)


if __name__ == '__main__':
    unittest.main()
