import sys,unittest,tempfile,json,io
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import update_client as u
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from release_signatures import signed_message

class GitHubTests(unittest.TestCase):
 def setUp(self):
  pin=patch.object(u,"pinned_repo",return_value="example/turbo");pin.start();self.addCleanup(pin.stop)
  self.key=Ed25519PrivateKey.generate()
  trust=patch.object(u,'trusted_key',return_value=self.key.public_key().public_bytes_raw().hex());trust.start();self.addCleanup(trust.stop)
 def signed(self,m):
  return json.dumps(dict(m,signature=self.key.sign(signed_message(m,'example/turbo')).hex())).encode()
 def manifest(self,**kwargs):
  return dict(schema=1,product='PokeBot Turbo',version='2.5.1',installer_url='https://github.com/example/turbo/releases/download/v2.5.1/PokeBot_Turbo_2.5.1_Setup.exe',sha256='0'*64,size=2048,notes='Test')|kwargs
 def test_repo_path(self):
  self.assertEqual(u.feed_source('example/turbo'),'https://github.com/example/turbo/releases/latest/download/latest.json')
 def test_reject_drive(self):
  for bad in ('G:/My Drive/latest.json','https://other.test/feed.json','https://github.com/example/turbo/../../other','example/..'):
   with self.assertRaises(ValueError):u.feed_source(bad)
 def test_correct_feed(self):
  with patch.object(u,'open_url',return_value=io.BytesIO(self.signed(self.manifest()))):self.assertEqual(u.read_feed('example/turbo')['version'],'2.5.1')
 def test_wrong_publisher(self):
  with patch.object(u,'open_url',return_value=io.BytesIO(self.signed(self.manifest(installer_url='https://github.com/other/turbo/releases/download/v2.5.1/PokeBot_Turbo_2.5.1_Setup.exe')))):
   with self.assertRaises(ValueError):u.read_feed('example/turbo')
 def test_accented_legacy(self):
  self.assertEqual(u.parse_manifest(json.dumps(self.manifest(product='PokéBot Turbo')).encode())['version'],'2.5.1')
 def test_pinned_legacy_migration(self):
  with tempfile.TemporaryDirectory() as t,patch.object(u,'CONFIG',Path(t)/'updates.json'),patch.object(u,'pinned_repo',return_value='example/turbo'):
   u.CONFIG.write_text(json.dumps(dict(url='G:/My Drive/latest.json',enabled=True,automatic=True)));c=u.load_config();self.assertTrue(c['url'].startswith('https://github.com/example/turbo'));self.assertTrue(c['automatic'])
 def test_fresh_pin(self):
  with tempfile.TemporaryDirectory() as t,patch.object(u,'CONFIG',Path(t)/'updates.json'),patch.object(u,'pinned_repo',return_value='example/turbo'):
   c=u.load_config();self.assertTrue(c['enabled']);self.assertFalse(c['automatic'])
 def test_repo_pinning(self):
  with patch.object(u,'pinned_repo',return_value='example/turbo'):
   with self.assertRaises(ValueError):u.feed_source('other/turbo')
if __name__=='__main__':unittest.main()
