import sys, unittest, tempfile, json, hashlib, struct, zipfile, io
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from github_update_policy import release_repo, verify_destination
import update_client as u

REPO = 'example/turbo'
FEED = 'https://github.com/example/turbo/releases/latest/download/latest.json'

class ReleasePolicyTests(unittest.TestCase):
    def test_valid_release_urls(self):
        self.assertEqual(release_repo(FEED), REPO)
        for target in ('https://github.com/example/turbo/releases/download/v2.5.5/latest.json',
                       'https://github.com/example/turbo/releases/download/v2.5.5/PokeBot_Turbo_2.5.5_Setup.exe',
                       'https://release-assets.githubusercontent.com/github-production-release-asset/123?token=abc',
                       'https://objects.githubusercontent.com/github-production-release-asset/123'):
            verify_destination(target, REPO)
    def test_block_redirects(self):
        for target in ('https://evil.example/file', 'https://github.com/other/turbo/releases/download/v2.5.5/latest.json',
                       'https://github.com/example/turbo/issues/1', 'http://release-assets.githubusercontent.com/a',
                       'https://release-assets.githubusercontent.com.evil.example/a', 'https://user@release-assets.githubusercontent.com/a',
                       'https://release-assets.githubusercontent.com:444/a', 'https://release-assets.githubusercontent.com/a#x',
                       'https://github.com/example/turbo/releases/download/v2.5.5/%2e%2e',
                       'https://github.com/example/turbo/releases/latest/download/latest.json?x=1'):
            with self.subTest(target=target), self.assertRaises(ValueError):
                verify_destination(target, REPO)
    def test_no_untrusted_initial_url(self):
        for target in ('https://release-assets.githubusercontent.com/a', 'https://github.com/example/turbo/../other/releases/latest/download/latest.json', 'https://evil.example/file'):
            with self.assertRaises(ValueError): release_repo(target)
    def test_handler_blocks_before_network(self):
        with self.assertRaises(ValueError):
            u.HTTPSRedirect(REPO).redirect_request(None, None, 302, '', {}, 'https://evil.example/file')
    def test_payload_repository_binding(self):
        with tempfile.TemporaryDirectory() as t, patch.object(u, 'pinned_repo', return_value=REPO):
            p=Path(t)/'setup.exe'
            for repo in (REPO, 'other/turbo', ''):
                buf=io.BytesIO()
                with zipfile.ZipFile(buf,'w') as z:
                    z.writestr('PokeBot/release.json', json.dumps(dict(name='PokeBot Turbo', version='2.5.5', github_repository=repo)))
                payload=buf.getvalue()
                p.write_bytes(b'MZ'+payload+u.MAGIC+struct.pack('<Q',len(payload))+hashlib.sha256(payload).digest())
                if repo==REPO: u.validate_payload(p,'2.5.5')
                else:
                    with self.assertRaises(ValueError): u.validate_payload(p,'2.5.5')
