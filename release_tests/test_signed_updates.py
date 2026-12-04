import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import update_client as u
from release_signatures import signed_message, verify_manifest, runtime_self_test

REPO = 'example/turbo'
M = dict(schema=1, product='PokeBot Turbo', version='2.5.7', size=4096,
         sha256='a'*64, notes='Test release',
         installer_url='https://github.com/example/turbo/releases/download/v2.5.7/PokeBot_Turbo_2.5.7_Setup.exe')

class SignatureTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.pub = self.key.public_key().public_bytes_raw().hex()
        self.m = dict(M, signature=self.key.sign(signed_message(M, REPO)).hex())

    def verify(self, m=None, repo=REPO, key=None):
        return verify_manifest(json.dumps(self.m if m is None else m).encode(), repo, self.pub if key is None else key)

    def test_valid(self):
        runtime_self_test()
        self.assertEqual(self.verify(), M)
        self.assertEqual(self.verify(dict(reversed(list(self.m.items())))), M)

    def test_every_signed_field_tampering(self):
        for field, value in [('version','2.5.8'), ('notes','Changed'), ('sha256','b'*64),
                             ('size',8192), ('installer_url',M['installer_url']+'x'),
                             ('schema',True), ('product','PokéBot Turbo')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(dict(self.m, **{field:value}))

    def test_wrong_key_and_repo(self):
        with self.assertRaises(ValueError):
            self.verify(key=Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex())
        with self.assertRaises(ValueError):
            self.verify(repo='another/turbo')

    def test_no_key_no_signature_and_extra_field(self):
        for m in (M, dict(self.m, signature='0'*128), dict(self.m, unexpected='x')):
            with self.assertRaises(ValueError): self.verify(m)
        with self.assertRaises(ValueError): self.verify(key='')

    def test_duplicate_fields(self):
        raw=json.dumps(self.m).replace('"schema": 1', '"schema": 1, "schema": 1', 1)
        with self.assertRaises(ValueError):
            verify_manifest(raw, REPO, self.pub)

    def test_unsigned_feed_rejected_and_unenrolled_no_network(self):
        with patch.object(u,'pinned_repo',return_value=REPO), patch.object(u,'trusted_key',return_value=self.pub), patch.object(u,'open_url',return_value=io.BytesIO(json.dumps(M).encode())):
            with self.assertRaises(ValueError): u.read_feed(REPO)
        with patch.object(u,'pinned_repo',return_value=REPO), patch.object(u,'trusted_key',return_value=''), patch.object(u,'open_url') as network:
            with self.assertRaises(ValueError): u.read_feed(REPO)
            network.assert_not_called()

    def test_signed_feed_upgrade_and_no_downgrade(self):
        with patch.object(u,'pinned_repo',return_value=REPO), patch.object(u,'trusted_key',return_value=self.pub):
            for installed, expected in [('2.5.6',True), ('2.5.7',False), ('2.5.8',False)]:
                with patch.object(u,'current',return_value=installed), patch.object(u,'open_url',return_value=io.BytesIO(json.dumps(self.m).encode())):
                    self.assertEqual(u.check(REPO) is not None, expected)

    def test_startup_no_key(self):
        with patch.object(u,'load_config',return_value={'enabled':True,'url':REPO}), patch.object(u,'trusted_key',return_value=''), patch.object(u,'log_status'), patch.object(u,'check') as check:
            self.assertEqual(u.startup(Path('.')),0)
            check.assert_not_called()

    def test_embedded_key_cannot_change(self):
        import tempfile, struct, zipfile, hashlib
        with tempfile.TemporaryDirectory() as temp, patch.object(u,'pinned_repo',return_value=REPO), patch.object(u,'trusted_key',return_value=self.pub):
            p=Path(temp)/'setup.exe'
            for key in (self.pub, '', 'a'*64):
                data=io.BytesIO()
                with zipfile.ZipFile(data,'w') as z:
                    z.writestr('PokeBot/release.json',json.dumps(dict(name='PokeBot Turbo',version='2.5.7',github_repository=REPO,update_public_key=key)))
                b=data.getvalue()
                p.write_bytes(b'MZ'+b+u.MAGIC+struct.pack('<Q',len(b))+hashlib.sha256(b).digest())
                if key==self.pub: u.validate_payload(p,'2.5.7')
                else:
                    with self.assertRaises(ValueError): u.validate_payload(p,'2.5.7')
