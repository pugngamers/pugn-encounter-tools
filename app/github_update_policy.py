"""Restrict release downloads to GitHub and its release asset CDN (GPL-3.0)."""
from urllib.parse import urlsplit
import re

ASSET_HOSTS = frozenset({'release-assets.githubusercontent.com', 'objects.githubusercontent.com', 'github-releases.githubusercontent.com'})
RELEASE_PATH = re.compile(r'/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})/releases/(?:latest/download/latest\.json|download/v(?:0|[1-9]\d{0,5})\.(?:0|[1-9]\d{0,5})\.(?:0|[1-9]\d{0,5})/(?:latest\.json|PokeBot_Turbo_\d+\.\d+\.\d+_Setup\.exe))')


def _parts(url):
    if not isinstance(url, str) or any(ord(c) < 33 for c in url) or '\\' in url:
        raise ValueError('Invalid GitHub release URL.')
    p = urlsplit(url)
    if p.scheme != 'https' or p.username is not None or p.password is not None or p.port not in (None, 443) or p.fragment:
        raise ValueError('Release downloads require standard HTTPS without credentials.')
    return p


def release_repo(url):
    p = _parts(url)
    match = RELEASE_PATH.fullmatch(p.path) if p.hostname == 'github.com' and not p.query else None
    if not match or match[1].split('/')[1] in ('.', '..'):
        raise ValueError('Expected a GitHub release asset URL.')
    return match[1].lower()


def verify_destination(url, repo):
    p = _parts(url)
    if p.hostname == 'github.com' and release_repo(url) == repo.lower():
        return
    if p.hostname in ASSET_HOSTS and p.path.startswith('/') and len(p.path) > 1:
        return
    raise ValueError('Release download redirected outside the trusted GitHub repository or asset hosts.')
