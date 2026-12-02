import logging

import httpx

log = logging.getLogger("telegram")


async def send_messages(token: str, chat_id: str, messages: list[str]) -> None:
    """Send to Telegram; without credentials just print (convenient for local runs)."""
    if not token or not chat_id:
        for m in messages:
            print("\n--- DIGEST (Telegram is not configured) ---\n" + m + "\n-------------------------------------------")
        return
    async with httpx.AsyncClient(timeout=30) as client:
        for m in messages:
            resp = await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": m, "parse_mode": "HTML", "disable_web_page_preview": True})
            resp.raise_for_status()
