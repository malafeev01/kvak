import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Resp:
    def __init__(self, status=200, payload=None, not_json=False, text=None, headers=None):
        self.status_code, self._payload, self._not_json = status, payload, not_json
        self.text = text if text is not None else ("" if payload is None else json.dumps(payload))
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._not_json:
            raise ValueError("not json")
        return self._payload


class MapClient:
    """Fake httpx client: url -> Resp (or a list of Resp consumed in order). Unknown URL = test failure."""

    def __init__(self, responses):
        self.responses = {k: (list(v) if isinstance(v, list) else v) for k, v in responses.items()}
        self.calls = []
        self.posted = []

    async def get(self, url, headers=None):
        self.calls.append(url)
        if headers:
            self.headers = getattr(self, "headers", []) + [(url, headers)]
        if url not in self.responses:
            raise AssertionError(f"unexpected request: {url}")
        r = self.responses[url]
        return r.pop(0) if isinstance(r, list) else r

    async def post(self, url, json=None):
        """Keyed as 'POST <url>'; the body is recorded in self.posted."""
        self.posted.append((url, json))
        return await self.get(f"POST {url}")


def load_recording(name: str) -> "MapClient":
    """Replay traffic saved by scripts/record_fixture.py."""
    entries = load_fixture(name)
    return MapClient({e["url"]: Resp(e["status"], e["json"], not_json=e["json"] is None, text=e.get("text"),
                                     headers=e.get("headers")) for e in entries})
