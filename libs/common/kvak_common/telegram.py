"""Minimal Telegram Bot API client shared by the bot and the notifier."""
import asyncio
import logging

import httpx

log = logging.getLogger("telegram")

API = "https://api.telegram.org"


class TelegramError(Exception):
    pass


class ChatUnavailable(TelegramError):
    """The user blocked the bot, left the group, or the chat no longer exists: stop sending to it."""


def _is_chat_gone(code: int, description: str) -> bool:
    d = description.lower()
    return code == 403 or (code == 400 and ("chat not found" in d or "deactivated" in d or "kicked" in d))


class TelegramClient:
    def __init__(self, token: str, http: httpx.AsyncClient, max_retries: int = 5):
        self._base = f"{API}/bot{token}"
        self._http = http
        self._max_retries = max_retries

    async def call(self, method: str, request_timeout: float | None = None, **params):
        for attempt in range(self._max_retries):
            kwargs = {"json": params}
            if request_timeout is not None:
                kwargs["timeout"] = request_timeout
            resp = await self._http.post(f"{self._base}/{method}", **kwargs)
            try:
                data = resp.json()
            except ValueError:
                data = {"ok": False, "error_code": resp.status_code, "description": resp.text[:200]}
            if data.get("ok"):
                return data.get("result")
            code = int(data.get("error_code") or resp.status_code)
            description = str(data.get("description", ""))
            if code == 429:   # flood control: Telegram says how long to wait
                delay = float((data.get("parameters") or {}).get("retry_after", 1)) + 0.5
                log.warning("%s: rate limited, sleeping %.1fs", method, delay)
                await asyncio.sleep(delay)
                continue
            if code >= 500:
                await asyncio.sleep(2 ** attempt)
                continue
            if _is_chat_gone(code, description):
                raise ChatUnavailable(f"{method}: {code} {description}")
            raise TelegramError(f"{method}: {code} {description}")
        raise TelegramError(f"{method}: gave up after {self._max_retries} attempts")

    async def send_message(self, chat_id: int | str, text: str, **extra) -> dict:
        """extra: more sendMessage parameters (reply_markup, reply_parameters). Returns the sent Message."""
        return await self.call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
                               link_preview_options={"is_disabled": True}, **extra)

    async def get_updates(self, offset: int | None, timeout: int = 50) -> list[dict]:
        params = {"timeout": timeout, "allowed_updates": ["message", "my_chat_member"]}
        if offset is not None:
            params["offset"] = offset
        return await self.call("getUpdates", request_timeout=timeout + 15, **params)
