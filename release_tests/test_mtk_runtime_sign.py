import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
spec=importlib.util.spec_from_file_location("runtime_sign",Path(__file__).resolve().parents[1]/"integrations/mtk_radio_helper/runtime_sign.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class TestRuntimeSign(unittest.TestCase):
    def test_sign(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);root=p/"runtime";root.mkdir();(root/"fixture.bin").write_bytes(b"fixture")
            key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
            private=p/"private.pem";private.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            public=p/"public.der"
            self.assertEqual(m.sign(root,private,public),1)
            raw=(root/"pugn-runtime.json").read_bytes()
            self.assertEqual(set(json.loads(raw)["files"]),{"fixture.bin"})
            serialization.load_der_public_key(public.read_bytes()).verify((root/"pugn-runtime.sig").read_bytes(),m.DOMAIN+raw,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
            with self.assertRaises(ValueError):m.inventory(root)
    def test_bad_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"bad!.bin").write_bytes(b"x")
            with self.assertRaises(ValueError):m.inventory(root)
if __name__=="__main__":unittest.main()
