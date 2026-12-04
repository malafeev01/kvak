"""CloudWatch alarm -> SNS -> this function -> the admin chat in Telegram (the same chat as /feedback).

Covers what the watchdog cannot report itself: the server, Docker or the database being down (see monitoring.tf).
The bot token and the chat id are read from SSM, like on the server.
"""
import html
import json
import os
import urllib.request

import boto3

_ssm = boto3.client("ssm")
_cache = {}


def _param(name: str) -> str:
    if name not in _cache:
        _cache[name] = _ssm.get_parameter(Name=f"{os.environ['PARAM_PREFIX']}/{name}",
                                          WithDecryption=True)["Parameter"]["Value"]
    return _cache[name]


def format_alarm(alarm: dict) -> str:
    state = alarm.get("NewStateValue")
    icon = {"ALARM": "🚨", "OK": "✅"}.get(state, "❔")
    title = html.escape(alarm.get("AlarmDescription") or alarm.get("AlarmName", "?"))
    reason = html.escape(alarm.get("NewStateReason", ""))[:600]
    head = {"ALARM": "AWS", "OK": "AWS, починилось"}.get(state, f"AWS, {state}")
    return f"{icon} <b>{head}:</b> {title}\n<i>{html.escape(alarm.get('AlarmName', ''))}</i>\n{reason}"


def handler(event, context):
    for record in event.get("Records", []):
        message = record["Sns"]["Message"]
        try:
            text = format_alarm(json.loads(message))
        except ValueError:
            text = "🚨 <b>AWS:</b> " + html.escape(message)[:1000]
        body = json.dumps({"chat_id": _param("FEEDBACK_CHAT_ID"), "text": text, "parse_mode": "HTML"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{_param('TELEGRAM_BOT_TOKEN')}/sendMessage",
                                     data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:   # an error fails the call: SNS retries it
            resp.read()
