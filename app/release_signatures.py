"""Publisher-authenticated release manifests. GPL-3.0."""
import json
import re

FIELDS = frozenset(("schema", "product", "version", "installer_url", "sha256", "size", "notes"))
DOMAIN = b"PokeBot Turbo signed manifest v1\x00"


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Duplicate release manifest field.")
        obj[k] = v
    return obj


def decode_manifest(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def key_bytes(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Publisher public key is missing or invalid. Install a trusted keyed release manually.")
    return bytes.fromhex(key)


def signed_message(manifest, repo):
    if not isinstance(manifest, dict) or set(manifest) != FIELDS:
        raise ValueError("Unexpected signed release manifest fields.")
    if type(manifest["schema"]) is not int or manifest["schema"] != 1 or manifest["product"] != "PokeBot Turbo":
        raise ValueError("Unexpected signed release schema or product.")
    if type(manifest["size"]) is not int or any(not isinstance(manifest[k], str) for k in FIELDS - {"schema", "size"}):
        raise ValueError("Invalid release manifest field types.")
    return DOMAIN + repo.lower().encode("ascii") + b"\x00" + json.dumps(manifest, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def verify_manifest(raw, repo, public_key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    key = Ed25519PublicKey.from_public_bytes(key_bytes(public_key))
    m = decode_manifest(raw)
    if not isinstance(m, dict):
        raise ValueError("Expected a signed release manifest.")
    sig = m.pop("signature", None)
    if not isinstance(sig, str) or not re.fullmatch(r"[0-9a-f]{128}", sig):
        raise ValueError("Missing or invalid publisher signature.")
    try:
        key.verify(bytes.fromhex(sig), signed_message(m, repo))
    except InvalidSignature as exc:
        raise ValueError("Publisher signature verification failed.") from exc
    return m


def runtime_self_test():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    key.public_key().verify(key.sign(DOMAIN), DOMAIN)
