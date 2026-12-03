"""kvak.me/j/<vacancy id>?u=<url>&s=<signature>: count the click, redirect to the vacancy.

Behind CloudFront (path /j/*). The signature is checked first (kvak_common/links.py signs the same way), so the
domain is never an open redirect. Only a per-day counter per vacancy is stored: no IP, no user agent, no cookies.
Known crawlers are redirected but not counted.
"""
import base64
import hashlib
import hmac
import os
import re
import time

import boto3

_ssm = boto3.client("ssm")
_ddb = boto3.client("dynamodb")
_secret = None
_PATH = re.compile(r"/j/(\d{1,15})/?")
_CRAWLER = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|embedly|curl|wget|python-requests", re.I)
HOME = os.environ.get("SITE_URL", "https://kvak.me")


def _get_secret() -> bytes:
    global _secret
    if _secret is None:
        _secret = _ssm.get_parameter(Name=os.environ["LINK_SECRET_PARAM"], WithDecryption=True)["Parameter"]["Value"].encode()
    return _secret


def sign(secret: bytes, vacancy_id: str, url: str) -> str:
    digest = hmac.new(secret, f"{vacancy_id}\n{url}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest)[:22].decode()


def _redirect(location: str) -> dict:
    return {"statusCode": 302, "headers": {"Location": location, "Cache-Control": "no-store",
                                           "Referrer-Policy": "strict-origin-when-cross-origin"}}


def handler(event, context):
    m = _PATH.fullmatch(event.get("rawPath") or "")
    params = event.get("queryStringParameters") or {}
    url, sig = params.get("u", ""), params.get("s", "")
    if not m or not url.startswith(("https://", "http://")) or not hmac.compare_digest(sign(_get_secret(), m[1], url), sig):
        return _redirect(HOME)
    if not _CRAWLER.search((event.get("headers") or {}).get("user-agent", "")):
        try:
            _ddb.update_item(
                TableName=os.environ["CLICKS_TABLE"],
                Key={"day": {"S": time.strftime("%Y-%m-%d", time.gmtime())}, "vacancy_id": {"N": m[1]}},
                UpdateExpression="ADD clicks :one", ExpressionAttributeValues={":one": {"N": "1"}})
        except Exception as e:   # counting must never break the redirect
            print(f"click not counted: {e!r}")
    return _redirect(url)
