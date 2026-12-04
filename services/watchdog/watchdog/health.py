"""Health checks of the whole pipeline, reported to the admin chat (FEEDBACK_CHAT_ID) by the watchdog.

Every few minutes: gather() collects facts (DB, the published stats.json), evaluate() turns them into the problems
that exist right now ({key: message}), sync() compares them with the open alerts in the `alerts` table and sends
one message with what started and what is over. A problem is reported once when it starts and once when it ends.
"""
from __future__ import annotations

import html
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Awaitable, Callable, Optional

log = logging.getLogger("watchdog.health")

STALE_COMPANY = timedelta(hours=6)       # an active company without a successful scan for this long
STUCK_DIGEST = timedelta(minutes=15)     # a finished run whose digest has not gone out yet
DIGEST_FAILED_WINDOW = timedelta(hours=6)
STALE_STATS = timedelta(minutes=30)      # stats.json is rebuilt every 5 minutes
FAILING_SHARE = 0.5                      # this share of companies failed in the last run
MAX_MESSAGE = 3800                       # Telegram allows 4096


@dataclass
class Facts:
    now: datetime
    scan_interval_minutes: int = 30
    last_finished: Optional[datetime] = None          # the last completed / partial run
    last_run_total: int = 0
    last_run_failed: int = 0
    companies: list[dict] = field(default_factory=list)   # id, name, status, last_ok_at, created_at, error
    stuck_digests: int = 0
    digest_failed: int = 0                             # chats the last digest could not reach
    digest_failed_at: Optional[datetime] = None
    stats_checked: bool = False
    stats_modified: Optional[datetime] = None
    stats_error: Optional[str] = None


def ago(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} мин"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"
    return f"{hours // 24} дн"


def _short(text: Optional[str], limit: int = 200) -> str:
    text = (text or "").strip()
    return html.escape(text if len(text) <= limit else text[:limit] + "…")


def scan_stale_after(interval_minutes: int) -> timedelta:
    return max(timedelta(hours=2), timedelta(minutes=4 * interval_minutes))


def evaluate(f: Facts) -> dict[str, str]:
    """The problems that exist now: {alert key: HTML message}."""
    problems: dict[str, str] = {}
    stale = f.last_finished is not None and f.now - f.last_finished > scan_stale_after(f.scan_interval_minutes)
    if stale:
        problems["scan:stale"] = f"🔴 Нет завершённых обходов уже {ago(f.now - f.last_finished)}"
    elif f.last_run_total and f.last_run_failed / f.last_run_total >= FAILING_SHARE:
        problems["scan:failing"] = (f"🔴 В последнем обходе упали {f.last_run_failed} из {f.last_run_total} компаний")

    if not stale:   # when nothing is scanned every company looks stale: the scan alert says it all
        for c in f.companies:
            name = html.escape(c["name"])
            error = f": {_short(c.get('error'))}" if c.get("error") else ""
            if c["status"] == "degraded":
                problems[f"company:{c['id']}"] = f"🟠 {name} — degraded{error}"
            else:
                since = c.get("last_ok_at") or c["created_at"]
                if f.now - since > STALE_COMPANY:
                    when = f"нет успешного обхода {ago(f.now - since)}"
                    problems[f"company:{c['id']}"] = f"🟠 {name} — {when}{error}"

    if f.stuck_digests:
        problems["digest:stuck"] = (f"🔴 Рассылка не ушла: обходов, ждущих отправки дольше "
                                    f"{ago(STUCK_DIGEST)}: {f.stuck_digests}")
    if f.digest_failed and f.digest_failed_at and f.now - f.digest_failed_at < DIGEST_FAILED_WINDOW:
        problems["digest:failed"] = (f"🟠 Последняя рассылка не дошла до чатов: {f.digest_failed} "
                                     f"(ошибки Telegram, см. логи notifier)")

    if f.stats_checked:
        if f.stats_error:
            problems["site:stats"] = f"🟠 stats.json на сайте недоступен: {_short(f.stats_error)}"
        elif f.stats_modified and f.now - f.stats_modified > STALE_STATS:
            problems["site:stats"] = f"🟠 Статистика на сайте не обновлялась {ago(f.now - f.stats_modified)}"
    return problems


def _strip_icon(message: str) -> str:
    return message.split(" ", 1)[1] if message[:1] in "🔴🟠" else message


def format_report(opened: dict[str, str], resolved: dict[str, str]) -> str:
    lines = []
    if opened:
        lines += ["🚨 <b>Kvak: проблемы</b>"] + list(opened.values())
    if resolved:
        if lines:
            lines.append("")
        lines += ["✅ <b>Починилось</b>"] + [_strip_icon(m) for m in resolved.values()]
    text, kept = "", 0
    for line in lines:
        if len(text) + len(line) + 1 > MAX_MESSAGE:
            return text + f"… и ещё {len(lines) - kept}"
        text += line + "\n"
        kept += 1
    return text.rstrip("\n")


async def sync(pool, notify: Optional[Callable[[str], Awaitable[object]]], current: dict[str, str]) -> str | None:
    """Report what changed since the last check and store the open alerts. Returns the message (None: no change).
    If sending fails, nothing is stored: the next check tries again."""
    stored = {r["key"]: r["message"] for r in await pool.fetch("SELECT key, message FROM alerts")}
    opened = {k: m for k, m in current.items() if k not in stored}
    resolved = {k: m for k, m in stored.items() if k not in current}
    if not opened and not resolved:
        return None
    text = format_report(opened, resolved)
    if notify is None:
        log.warning("admin chat is not configured, alert not sent:\n%s", text)
    else:
        await notify(text)
    async with pool.acquire() as conn:
        async with conn.transaction():
            for key, message in opened.items():
                await conn.execute("INSERT INTO alerts (key, message) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                                   key, message)
            if resolved:
                await conn.execute("DELETE FROM alerts WHERE key = ANY($1::text[])", list(resolved))
    log.info("alerts: %d opened, %d resolved", len(opened), len(resolved))
    return text


async def gather(pool, http=None, stats_url: str = "", scan_interval_minutes: int = 30) -> Facts:
    f = Facts(now=await pool.fetchval("SELECT now()"), scan_interval_minutes=scan_interval_minutes)
    last = await pool.fetchrow(
        """SELECT r.finished_at, r.total,
                  (SELECT count(*) FROM scan_run_items i WHERE i.run_id = r.id AND i.status = 'failed') AS failed
           FROM scan_runs r WHERE r.status IN ('completed', 'partial')
           ORDER BY r.finished_at DESC LIMIT 1""")
    if last:
        f.last_finished, f.last_run_total, f.last_run_failed = last["finished_at"], last["total"], last["failed"]
    rows = await pool.fetch(
        """SELECT c.id, c.name, c.status, c.last_ok_at, c.created_at,
                  (SELECT i.error FROM scan_run_items i WHERE i.company_id = c.id AND i.status = 'failed'
                   ORDER BY i.finished_at DESC NULLS LAST LIMIT 1) AS error
           FROM companies c
           WHERE c.status = 'degraded'
              OR (c.status = 'active' AND coalesce(c.last_ok_at, c.created_at) < now() - $1::interval)
           ORDER BY c.name""", STALE_COMPANY)
    f.companies = [dict(r) for r in rows]
    f.stuck_digests = await pool.fetchval(
        """SELECT count(*) FROM scan_runs
           WHERE status IN ('completed', 'partial') AND notified_at IS NULL
             AND finished_at < now() - $1::interval AND finished_at > now() - interval '1 day'""", STUCK_DIGEST)
    failed = await pool.fetchrow(
        "SELECT digest_failed, notified_at FROM scan_runs WHERE digest_failed IS NOT NULL "
        "ORDER BY notified_at DESC NULLS LAST LIMIT 1")
    if failed:
        f.digest_failed, f.digest_failed_at = failed["digest_failed"], failed["notified_at"]
    if stats_url and http is not None:
        f.stats_checked = True
        try:
            resp = await http.get(stats_url, timeout=15)
            if resp.status_code != 200:
                f.stats_error = f"HTTP {resp.status_code}"
            elif resp.headers.get("last-modified"):
                f.stats_modified = parsedate_to_datetime(resp.headers["last-modified"])
        except Exception as e:   # network, DNS, a bad header
            f.stats_error = f"{type(e).__name__}: {e}"
    return f
