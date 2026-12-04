import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import sign_release as signer
from release_signatures import verify_manifest

class OfflineSigningTests(unittest.TestCase):
    def test_sign_exact_artifact_and_reject_wrong_key(self):
        repo = 'example/turbo'
        password = 'ephemeral-test-only-12345'
        key = Ed25519PrivateKey.generate()
        public = signer.public_hex(key)
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            private = folder/'private.pem'
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode())))
            name = 'PokeBot_Turbo_2.5.6_Setup.exe'
            installer = folder/name
            def stage(pub):
                archive = io.BytesIO()
                with zipfile.ZipFile(archive,'w') as z:
                    z.writestr('PokeBot/release.json',json.dumps(dict(name='PokeBot Turbo',version='2.5.6',
                              github_repository=repo,update_public_key=pub)))
                payload = archive.getvalue()
                installer.write_bytes(b'MZ'+b'0'*2048+payload+signer.updater.MAGIC+
                                      struct.pack('<Q',len(payload))+hashlib.sha256(payload).digest())
                m = dict(schema=1,product='PokeBot Turbo',version='2.5.6',size=installer.stat().st_size,
                         sha256=hashlib.sha256(installer.read_bytes()).hexdigest(),notes='Test only',
                         installer_url=f'https://github.com/{repo}/releases/download/v2.5.6/{name}')
                (folder/'latest.unsigned.json').write_text(json.dumps(m))
                return m
            with patch.object(signer.updater,'pinned_repo',return_value=repo), patch.object(signer.updater,'trusted_key',return_value=''), patch('builtins.input',return_value='SIGN'), patch('getpass.getpass',return_value=password):
                stage('')
                with self.assertRaises(ValueError): signer.sign(folder,private,repo)
                self.assertFalse((folder/'latest.json').exists())
                expected=stage(public)
                original=installer.read_bytes()
                installer.write_bytes(original+b'x')
                with self.assertRaises(ValueError): signer.sign(folder,private,repo)
                installer.write_bytes(original)
                signer.sign(folder,private,repo)
                self.assertEqual(verify_manifest((folder/'latest.json').read_bytes(),repo,public),expected)
                with self.assertRaises(FileExistsError): signer.sign(folder,private,repo)
