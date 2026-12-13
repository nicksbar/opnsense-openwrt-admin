import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import publish_release as p


class PublishingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'openwrt-admin-0.1.0.tar.gz').write_bytes(b'archive')
        (self.root / 'openwrt-admin-0.1.0.tar.gz.sha256').write_bytes(b'checksum')
        self.info = dict(id=12, draft=True, upload_url='https://uploads.example.invalid/assets{?name}')
        self.calls = []

    def fake(self, req, timeout):
        url = req if isinstance(req, str) else req.full_url
        method = 'GET' if isinstance(req, str) else req.get_method()
        self.calls.append((url, method, req))
        if url.endswith('/tags/v0.1.0'):
            return io.BytesIO(json.dumps(self.info).encode())
        if '?per_page' in url:
            return io.BytesIO(json.dumps(getattr(self, 'assets', [])).encode())
        if '/download/' in url:
            return io.BytesIO(getattr(self, 'download', b'archive'))
        return io.BytesIO(b'{}')

    def publish(self, provider='github'):
        with mock.patch.object(p.urllib.request, 'urlopen', side_effect=self.fake), contextlib_redirect():
            p.publish(provider, 'https://api.example.invalid', 'owner/repo', 'v0.1.0', self.root, 'synthetic-token')

    def test_upload_before_finalizing_draft_on_both_hosts(self):
        for provider in ('github', 'gitea'):
            self.calls = []; self.publish(provider)
            self.assertEqual([c[1] for c in self.calls], ['GET', 'GET', 'POST', 'POST', 'PATCH'])
            self.assertIn(b'"draft":false', self.calls[-1][2].data)

    def test_different_existing_asset_refuses_overwrite(self):
        self.assets = [dict(name='openwrt-admin-0.1.0.tar.gz', browser_download_url='https://downloads.example.invalid/download/archive')]
        self.download = b'different'
        with self.assertRaises(ValueError): self.publish()
        self.assertEqual([c[1] for c in self.calls], ['GET', 'GET', 'GET'])
        self.assertIsInstance(self.calls[-1][2], str)  # no credential-bearing API request

    def test_matching_asset_is_not_uploaded_again(self):
        self.assets = [dict(name='openwrt-admin-0.1.0.tar.gz', browser_download_url='https://downloads.example.invalid/download/archive')]
        self.info['draft'] = False
        self.publish()
        self.assertEqual([c[1] for c in self.calls], ['GET', 'GET', 'GET', 'POST'])

    def test_missing_release_created_as_draft(self):
        original = self.fake
        def fake(req, timeout):
            if req.full_url.endswith('/tags/v0.1.0'):
                raise urllib.error.HTTPError(req.full_url, 404, 'missing', {}, None)
            if req.get_method() == 'POST' and req.full_url.endswith('/releases'):
                self.calls.append((req.full_url, 'POST', req))
                return io.BytesIO(json.dumps(self.info).encode())
            return original(req, timeout)
        with mock.patch.object(p.urllib.request, 'urlopen', side_effect=fake), contextlib_redirect():
            p.publish('github', 'https://api.example.invalid', 'owner/repo', 'v0.1.0', self.root, 'synthetic-token')
        self.assertTrue(json.loads(self.calls[0][2].data)['draft'])


def contextlib_redirect():
    from contextlib import redirect_stdout
    return redirect_stdout(io.StringIO())

class AssetSecurityTests(unittest.TestCase):
    def test_private_asset_uses_scoped_auth(self):
        opener = mock.MagicMock()
        opener.open.return_value = io.BytesIO(b'private')
        asset = dict(browser_download_url='https://api.example.invalid/asset')
        with mock.patch.object(p.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(p.download_asset(asset, 'gitea', 'https://api.example.invalid/api/v1', 'synthetic'), b'private')
        self.assertEqual(opener.open.call_args.args[0].get_header('Authorization'), 'token synthetic')

    def test_cross_origin_redirect_strips_token_and_rejects_http(self):
        handler = p.AssetRedirect()
        request = p.urllib.request.Request('https://api.example.invalid/asset', headers={'Authorization': 'synthetic'})
        result = handler.redirect_request(request, None, 302, 'Found', {}, 'https://cdn.example.invalid/asset')
        self.assertIsNone(result.get_header('Authorization'))
        with self.assertRaises(ValueError):
            handler.redirect_request(request, None, 302, 'Found', {}, 'http://cdn.example.invalid/asset')
