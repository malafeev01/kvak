"""Record the REAL HTTP traffic of an adapter and save it as a replayable test fixture.
Stdlib only; run it on a machine with internet access.

    PYTHONPATH=libs/common:services/scan_worker python3 scripts/record_fixture.py greenhouse wargamingen
    PYTHONPATH=libs/common:services/scan_worker python3 scripts/record_fixture.py lever xm --region eu
    PYTHONPATH=libs/common:services/scan_worker python3 scripts/record_fixture.py bamboohr acme   # list + every detail call
    PYTHONPATH=libs/common:services/scan_worker python3 scripts/record_fixture.py custom bolt     # own career page (HTML)

It runs the adapter's own fetch(), so multi-request adapters (pagination, per-posting details) are recorded
completely. Output: tests/fixtures/recorded_<ats>_<token>.json = [{"url", "status", "json"}, ...]; responses that are not
JSON (HTML pages) are saved as "text" instead, with the cf-mitigated header if present.
Replay in a test:   from helpers import load_recording;  client = load_recording("recorded_bamboohr_acme.json")
Boards can be large (hundreds of KB): record small boards, or trim the file by hand.
"""
import argparse
import asyncio
import json
import urllib.error
import urllib.request
from pathlib import Path

from kvak_common.models import Company
from scan_worker.adapters import get_adapter


class _Resp:
    def __init__(self, status, payload, text="", headers=None):
        self.status_code, self._payload, self.text, self.headers = status, payload, text, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class RecordingClient:
    def __init__(self):
        self.log = []

    async def post(self, url, json=None):
        return await self.get(url, body=json)

    async def get(self, url, body=None):
        def do():
            data = None if body is None else globals()["json"].dumps(body).encode()
            headers = {"User-Agent": "kvak-fixture-recorder/0.2"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}
            except urllib.error.HTTPError as e:
                return e.code, e.read(), {k.lower(): v for k, v in e.headers.items()}

        status, body, headers = await asyncio.to_thread(do)
        text = body.decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
        entry = {"url": url if body is None else f"POST {url}", "status": status, "json": payload}
        if payload is None:
            entry["text"] = text
            if "cf-mitigated" in headers:
                entry["headers"] = {"cf-mitigated": headers["cf-mitigated"]}
        self.log.append(entry)
        return _Resp(status, payload, text, headers)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ats_type")
    parser.add_argument("token")
    parser.add_argument("--region", default="global")
    args = parser.parse_args()

    client = RecordingClient()
    company = Company(0, args.token, args.ats_type, args.region, args.token)
    try:
        vacancies = await get_adapter(args.ats_type).fetch(client, company)
    finally:
        out = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / f"recorded_{args.ats_type}_{args.token}.json"
        out.write_text(json.dumps(client.log, ensure_ascii=False, indent=1))
        print(f"saved {len(client.log)} responses to {out}")
    print(f"parser result: {len(vacancies)} vacancies")
    for v in vacancies[:10]:
        print(f" - {v.title} | {v.location} | {v.work_mode} | {len(v.description or '')} chars")


if __name__ == "__main__":
    asyncio.run(main())
