"""Thin client for the CollegeBasketballData (CBBD) API with an on-disk cache.

Every response is saved under data/raw/, so re-running a fetch or rebuilding the
site costs zero API calls. Only pass refresh=True for data that can still change
(the current season).
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://api.collegebasketballdata.com"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"


def _load_key():
    key = os.environ.get("CBBD_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            if line.strip().startswith("CBBD_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit(
            "No API key. Put CBBD_API_KEY=yourkey in "
            f"{env} (get a free key at https://collegebasketballdata.com/key)"
        )
    return key


class Client:
    def __init__(self, verbose=True):
        self._key = None
        self.verbose = verbose
        self.calls = 0
        self.remaining = None

    def _cache_path(self, path, params):
        clean = {k: v for k, v in sorted(params.items()) if v is not None}
        slug = path.strip("/").replace("/", "_") or "root"
        tag = "_".join(f"{k}-{v}" for k, v in clean.items())
        name = f"{slug}__{tag}" if tag else slug
        if len(name) > 150:
            name = slug + "__" + hashlib.sha1(tag.encode()).hexdigest()[:16]
        return RAW / f"{name}.json"

    def get(self, path, refresh=False, **params):
        params = {k: v for k, v in params.items() if v is not None}
        cache = self._cache_path(path, params)
        if cache.exists() and not refresh:
            return json.loads(cache.read_text())
        if self._key is None:
            self._key = _load_key()
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self._key}",
                "Accept": "application/json",
                "User-Agent": "ivyref-personal/0.1",
            },
        )
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    body = resp.read()
                    rem = resp.headers.get("X-CallLimit-Remaining")
                    if rem is not None:
                        self.remaining = int(rem)
                    break
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")[:200]
                if e.code == 429 and "quota" in msg.lower():
                    raise SystemExit(f"Monthly API quota exhausted: {msg}")
                if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise RuntimeError(f"{e.code} on {url}: {msg}") from None
            except urllib.error.URLError:
                if attempt < 5:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise
        self.calls += 1
        data = json.loads(body)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
        if self.verbose:
            n = len(data) if isinstance(data, list) else 1
            print(f"  GET {path} {params} -> {n} rows (remaining: {self.remaining})")
        return data

    def info(self):
        """Quota status. Costs no calls; never cached."""
        if self._key is None:
            self._key = _load_key()
        req = urllib.request.Request(
            BASE + "/info", headers={"Authorization": f"Bearer {self._key}"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
