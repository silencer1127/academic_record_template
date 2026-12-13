"""One HTTP client for every service: contact email from .env, polite pacing, and a response
cache in build/cache/http/ so re-running a command doesn't query the services again."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

USER_AGENT = "acad-academic-record/0.1"


class Http:
    def __init__(self, root: Path, refresh: bool = False,
                 transport: httpx.BaseTransport | None = None) -> None:
        env = {**dotenv_values(root / ".env"), **os.environ}
        self.email = (env.get("ACAD_CONTACT_EMAIL") or "").strip()
        self.cache = root / "build" / "cache" / "http"
        self.refresh = refresh
        self._last: dict[str, float] = {}
        self.fetched: dt.date | None = None  # when the last get()'s answer was really fetched
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT + (f" (mailto:{self.email})" if self.email else "")},
            timeout=30, follow_redirects=True, transport=transport)

    def require_email(self) -> str:
        if not self.email:
            raise RuntimeError("ACAD_CONTACT_EMAIL is not set in .env (see .env.example)")
        return self.email

    def _path(self, service: str, url: str, params: dict[str, Any]) -> Path:
        # The contact email is not part of the cache key (it never changes the answer).
        key = json.dumps([url, {k: v for k, v in sorted(params.items())
                                if k not in ("mailto", "email", "tool")}])
        return self.cache / service / (hashlib.sha1(key.encode()).hexdigest() + ".json")

    def get(self, service: str, url: str, params: dict[str, Any] | None = None,
            *, pace: float = 0.2, as_text: bool = False, anonymous: bool = False) -> Any:
        """GET a JSON (or text) response, from the cache when possible. 404 -> None.
        `anonymous` sends a User-Agent without the contact email (for scraped web pages)."""
        params = params or {}
        path = self._path(service, url, params)
        if path.exists() and not self.refresh:
            cached = json.loads(path.read_text(encoding="utf-8"))
            self.fetched = (dt.date.fromisoformat(cached["fetched"]) if cached.get("fetched")
                            else dt.date.fromtimestamp(path.stat().st_mtime))
            return cached["body"]
        wait = self._last.get(service, 0) + pace - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            headers = {"User-Agent": USER_AGENT} if anonymous else None
            response = self.client.get(url, params=params, headers=headers)
            self._last[service] = time.monotonic()
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            break
        if response.status_code == 404:
            body = None
        else:
            response.raise_for_status()
            body = response.text if as_text else response.json()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fetched = dt.date.today()
        path.write_text(json.dumps({"url": url, "fetched": self.fetched.isoformat(),
                                    "body": body}), encoding="utf-8")
        return body
