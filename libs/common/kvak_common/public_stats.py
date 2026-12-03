"""Aggregates for the public landing page (stdlib only).

Everything counts only *relevant* vacancies (the same Cyprus/remote filter as the digest), so the numbers describe
what a subscriber actually gets. "New" means a vacancy that appeared after its company's first (baseline) scan:
baseline vacancies were already on the board when we started watching, so they say nothing about the hiring pace.

Input rows come from one SQL query (collect_public_stats); timestamps ending in `_local` are naive Cyprus
time (converted by Postgres), so this module needs no time zone database. Used by GET /public/stats and by
`python -m api.export_stats` (the JSON that production uploads next to the landing page).
"""
import re
from collections import Counter
from datetime import datetime, timedelta
from statistics import median
from typing import Iterable, Mapping, Optional

from .links import tracked_url
from .relevance import is_relevant, mentions_cyprus

DAILY_DAYS = 30
HEATMAP_DAYS = 90
TOP_COMPANIES = 12
LATEST = 10
TOP_TECH = 20

_I = re.IGNORECASE

# role by title: the first matching rule wins, so the narrow ones go first
ROLES: list[tuple[str, str, re.Pattern]] = [
    ("qa", "QA и тестирование", re.compile(r"\bqa\b|quality assurance|\btest(?:ing)?\b|tester|\bsdet\b", _I)),
    ("devops", "DevOps / SRE", re.compile(
        r"devops|\bsre\b|site reliability|platform engineer|infrastructure|\binfra\b|cloud engineer|kubernetes"
        r"|sys(?:tem)?\s*admin|network engineer|\bnoc\b|\bit engineer|data cent(?:er|re)|\bdc\b", _I)),
    ("security", "Безопасность", re.compile(r"secur|appsec|pentest|\bsoc\b|\bciso\b", _I)),
    ("data", "Data / ML", re.compile(
        r"\bdata\b|machine learning|\bml\b|\bai\b|\bllm\b|analytics engineer|\bbi\b|\bdba\b|database|scientist", _I)),
    ("mobile", "Mobile", re.compile(r"\bios\b|android|mobile|flutter|react native|swift", _I)),
    ("gamedev", "Gamedev", re.compile(
        r"unity|unreal|\bgame|gameplay|level design|technical artist|\b[23]d\b|artist|animator|vfx", _I)),
    ("frontend", "Frontend", re.compile(
        r"front[\s-]*end|react|angular|\bvue|javascript|typescript|\bui developer|web developer", _I)),
    ("fullstack", "Fullstack", re.compile(r"full[\s-]*stack", _I)),
    ("embedded", "Embedded и системы", re.compile(
        r"embedded|firmware|kernel|\blinux\b|hardware|electronic|fpga|robotic|\bdriver developer|silicon", _I)),
    # [сc] — the Cyrillic "С" turns up in "С++ Development"
    ("backend", "Backend", re.compile(
        r"back[\s-]*end|server|python|\bjava\b|golang|\bgo\b|\bphp\b|node|\.net|[cс]#|[cс]\+\+|ruby|rust|scala"
        r"|kotlin|elixir|erlang", _I)),
    ("design", "Дизайн", re.compile(r"design|\bux\b|\bui\b|graphic|motion|illustrat|art director", _I)),
    ("product", "Продукт и проекты", re.compile(
        r"product (?:manager|owner|lead|director|management)|project manager|delivery|scrum|program manager|\bpm\b"
        r"|\bcpo\b", _I)),
    ("analyst", "Аналитика", re.compile(r"analyst|analytics", _I)),
    ("marketing", "Маркетинг и контент", re.compile(
        r"marketing|\bseo\b|\bsmm\b|content|copywrit|growth|\bppc\b|affiliate|user acquisition|\bua\b|\bcrm\b"
        r"|brand|social media|community|\bpr\b|public relations|\bevents?\b|writer|\bauthor\b|editor|translat|locali[sz]", _I)),
    ("presales", "Внедрение и пресейл", re.compile(
        r"solutions? (?:architect|engineer|consultant)|pre[\s-]*sales|field engineer|technical account"
        r"|implementation|integration|customer engineer|professional services", _I)),
    ("sales", "Продажи и BD", re.compile(
        r"sales|account (?:manager|executive)|business development|\bbdm?\b|partnership|partner manager", _I)),
    ("support", "Поддержка", re.compile(r"support|customer|client (?:service|success)|operator|helpdesk|\brma\b", _I)),
    ("hr", "HR и рекрутинг", re.compile(r"recruit|talent|\bhr\b|human resources|people|sourcer", _I)),
    ("finance", "Финансы, риски, legal", re.compile(
        r"complian|\baml\b|\bkyc\b|legal|lawyer|counsel|paralegal|account(?:ant|ing)|financ|\brisk\b|payment"
        r"|treasur|audit|\btax\b|dealer|trader|trading|controller", _I)),
    ("operations", "Операции", re.compile(
        r"operations|\bops\b|back[\s-]*office|verification|logistic|procure|supply|fraud|moderat|dispatch", _I)),
    ("office", "Офис и администрирование", re.compile(
        r"\boffice\b|assistant|administrat|reception|facilit|cleaner|driver|secretar|housekeep|chef|cook", _I)),
    ("leadership", "Руководство", re.compile(
        r"\bhead\b|director|\bvp\b|vice president|chief|\bc[etio]o\b|general manager|managing|engineering manager", _I)),
    ("dev", "Разработка без стека", re.compile(r"engineer|developer|programmer|architect|development", _I)),
]
OTHER_ROLE = ("other", "Другое")

SENIORITY: list[tuple[str, str, re.Pattern]] = [
    ("lead", "Lead и выше", re.compile(
        r"\blead\b|principal|\bstaff\b|\bhead\b|director|chief|\bvp\b|architect|\bc[tpi]o\b", _I)),
    ("senior", "Senior", re.compile(r"senior|\bsr\b", _I)),
    ("middle", "Middle", re.compile(r"middle|\bmid\b|intermediate", _I)),
    ("junior", "Junior", re.compile(r"junior|\bjr\b|entry[\s-]level|graduate", _I)),
    ("intern", "Стажировка", re.compile(r"intern|trainee|apprentice|student", _I)),
]
UNSPECIFIED_SENIORITY = ("unspecified", "Не указан")

# technologies mentioned in the title or the description
TECH: list[tuple[str, re.Pattern]] = [
    ("Python", re.compile(r"\bpython", _I)),
    ("Java", re.compile(r"\bjava\b(?!\s*script)", _I)),
    ("JavaScript", re.compile(r"javascript|\bjs\b", _I)),
    ("TypeScript", re.compile(r"typescript", _I)),
    ("Go", re.compile(r"golang|\bGo\b(?!\s+(?:to|ahead|beyond|live|further|the|above|through|out|back|with)\b)")),
    ("C# / .NET", re.compile(r"c#|\.net\b", _I)),
    ("C++", re.compile(r"c\+\+", _I)),
    ("PHP", re.compile(r"\bphp\b", _I)),
    ("Kotlin", re.compile(r"kotlin", _I)),
    ("Swift", re.compile(r"\bswift\b", _I)),
    ("Rust", re.compile(r"\brust\b", _I)),
    ("Scala", re.compile(r"\bscala\b", _I)),
    ("React", re.compile(r"\breact(?:\.?js)?\b", _I)),
    ("Angular", re.compile(r"angular", _I)),
    ("Vue", re.compile(r"\bvue(?:\.?js)?\b", _I)),
    ("Node.js", re.compile(r"node\.?js|\bnode\b", _I)),
    ("SQL", re.compile(r"\bsql\b|postgres|mysql|\bmssql\b|clickhouse", _I)),
    ("Kubernetes", re.compile(r"kubernetes|\bk8s\b", _I)),
    ("Docker", re.compile(r"docker", _I)),
    ("AWS", re.compile(r"\baws\b|amazon web services", _I)),
    ("GCP", re.compile(r"\bgcp\b|google cloud", _I)),
    ("Azure", re.compile(r"\bazure\b", _I)),
    ("Kafka", re.compile(r"kafka", _I)),
    ("Terraform", re.compile(r"terraform", _I)),
    ("Unity", re.compile(r"\bunity\b", _I)),
    ("Unreal", re.compile(r"unreal", _I)),
    ("LLM / GenAI", re.compile(r"\bllms?\b|gen(?:erative)?\s*ai|openai|\bgpt\b|langchain|\brag\b", _I)),
    ("Figma", re.compile(r"figma", _I)),
    ("Spark", re.compile(r"\bspark\b", _I)),
    ("Airflow", re.compile(r"airflow", _I)),
    ("Blockchain", re.compile(r"blockchain|solidity|web3|smart contract", _I)),
]

CITIES: list[tuple[str, str, re.Pattern]] = [
    ("limassol", "Лимасол", re.compile(r"limassol|lemesos|germasogeia|ypsonas", _I)),
    ("nicosia", "Никосия", re.compile(r"nicosia|lefkosia|strovolos", _I)),
    ("larnaca", "Ларнака", re.compile(r"larnaca|larnaka", _I)),
    ("paphos", "Пафос", re.compile(r"paphos|pafos", _I)),
]
_REMOTE_RE = re.compile(r"remote|home[\s-]*based|work(?:ing)? from home|anywhere|worldwide", _I)
_HYBRID_RE = re.compile(r"hybrid", _I)

# half-open ranges in days: [lo, hi)
LIFETIME_BUCKETS = [(0, 3, "< 3 дней"), (3, 7, "3–7"), (7, 14, "7–14"), (14, 30, "14–30"), (30, 60, "30–60"),
                    (60, None, "60+")]


def classify(rules, text: str, fallback: tuple[str, str]) -> tuple[str, str]:
    for key, label, rx in rules:
        if rx.search(text):
            return key, label
    return fallback


def work_mode(row: Mapping) -> str:
    mode = (row.get("work_mode") or "").lower()
    if mode in ("remote", "hybrid", "onsite"):
        return mode
    loc = row.get("location") or ""
    if _HYBRID_RE.search(loc):
        return "hybrid"
    if _REMOTE_RE.search(loc):
        return "remote"
    return "onsite" if loc else "unknown"


def cities(row: Mapping, company_city: Optional[str]) -> list[str]:
    """Cyprus cities of a relevant vacancy; 'cyprus' when the town is not named, 'remote' when it is not in Cyprus."""
    loc = row.get("location") or ""
    if not loc.strip():
        if work_mode(row) == "remote":
            return ["remote"]
        loc = company_city or ""
    found = [key for key, _, rx in CITIES if rx.search(loc)]
    if found:
        return found
    return ["cyprus"] if mentions_cyprus(loc) else ["remote"]


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _ranked(counter: Counter, labels: Mapping[str, str], order: Optional[list[str]] = None) -> list[dict]:
    keys = order if order is not None else [k for k, _ in counter.most_common()]
    total = sum(counter.values())
    return [{"key": k, "label": labels.get(k, k), "count": counter[k], "share": _pct(counter[k], total)}
            for k in keys if order is None or counter[k]]


def build_public_stats(vacancies: Iterable[Mapping], companies: Iterable[Mapping], now_local: datetime,
                       last_scan_at: Optional[datetime] = None, scan_interval_minutes: int = 30) -> dict:
    """vacancies: company_id, title, location, work_mode, url, first_seen_at (aware UTC), seen_local, closed_local,
    fresh (appeared after the company's baseline scan), description (open vacancies only).
    companies: id, name, city, domain (disabled ones left out by the caller)."""
    comp = {c["id"]: c for c in companies}
    today = now_local.date()
    week_ago = now_local - timedelta(days=7)
    month_ago = now_local - timedelta(days=30)
    daily_from = today - timedelta(days=DAILY_DAYS - 1)
    heat_from = now_local - timedelta(days=HEATMAP_DAYS)

    open_rows: list[Mapping] = []
    daily_new: Counter = Counter()
    daily_closed: Counter = Counter()
    heat = [[0] * 24 for _ in range(7)]
    heat_total = 0
    lifetimes: list[float] = []
    new_today = new_7d = new_30d = closed_7d = 0
    comp_open: Counter = Counter()
    comp_new7: Counter = Counter()
    comp_new30: Counter = Counter()

    for v in vacancies:
        c = comp.get(v["company_id"])
        if c is None or not is_relevant(v.get("location"), v.get("work_mode"), c.get("city")):
            continue
        seen, closed, fresh = v["seen_local"], v.get("closed_local"), bool(v.get("fresh"))
        if closed is None:
            open_rows.append(v)
            comp_open[c["id"]] += 1
        if fresh:
            if seen.date() == today:
                new_today += 1
            if seen >= week_ago:
                new_7d += 1
                comp_new7[c["id"]] += 1
            if seen >= month_ago:
                new_30d += 1
                comp_new30[c["id"]] += 1
            if seen.date() >= daily_from:
                daily_new[seen.date()] += 1
            if seen >= heat_from:
                heat[seen.weekday()][seen.hour] += 1
                heat_total += 1
            if closed is not None:
                lifetimes.append((closed - seen).total_seconds() / 86400)
        if closed is not None:
            if closed.date() >= daily_from:
                daily_closed[closed.date()] += 1
            if closed >= week_ago:
                closed_7d += 1

    roles: Counter = Counter()
    seniority: Counter = Counter()
    modes: Counter = Counter()
    city_count: Counter = Counter()
    tech: Counter = Counter()
    role_labels = {k: label for k, label, _ in ROLES} | {OTHER_ROLE[0]: OTHER_ROLE[1]}
    sen_labels = {k: label for k, label, _ in SENIORITY} | {UNSPECIFIED_SENIORITY[0]: UNSPECIFIED_SENIORITY[1]}
    city_labels = {k: label for k, label, _ in CITIES} | {"cyprus": "Кипр, город не указан", "remote": "Удалённо"}
    for v in open_rows:
        title = v.get("title") or ""
        roles[classify(ROLES, title, OTHER_ROLE)[0]] += 1
        seniority[classify(SENIORITY, title, UNSPECIFIED_SENIORITY)[0]] += 1
        modes[work_mode(v)] += 1
        for key in cities(v, comp[v["company_id"]].get("city")):
            city_count[key] += 1
        text = f"{title}\n{v.get('description') or ''}"
        for name, rx in TECH:
            if rx.search(text):
                tech[name] += 1

    open_total = len(open_rows)
    top = sorted(comp_open, key=lambda cid: (-comp_open[cid], comp[cid]["name"].lower()))[:TOP_COMPANIES]
    hot = sorted((cid for cid in comp_new30 if comp_new30[cid]),
                 key=lambda cid: (-comp_new30[cid], comp[cid]["name"].lower()))[:5]

    latest = sorted((v for v in open_rows if v.get("fresh")), key=lambda v: v["seen_local"], reverse=True)[:LATEST]

    lifetime: dict = {"sample": len(lifetimes)}
    if lifetimes:
        ordered = sorted(lifetimes)
        q = lambda p: round(ordered[min(len(ordered) - 1, int(p * len(ordered)))], 1)  # noqa: E731
        lifetime |= {
            "median_days": round(median(ordered), 1), "p25_days": q(0.25), "p75_days": q(0.75),
            "closed_within_7d": _pct(sum(d <= 7 for d in ordered), len(ordered)),
            "closed_within_14d": _pct(sum(d <= 14 for d in ordered), len(ordered)),
            "buckets": [{"label": label, "count": sum(lo <= d and (hi is None or d < hi) for d in ordered)}
                        for lo, hi, label in LIFETIME_BUCKETS],
        }

    return {
        "generated_at": now_local.isoformat(timespec="seconds"),
        "timezone": "Asia/Nicosia",
        "last_scan_at": last_scan_at.isoformat() if last_scan_at else None,
        "scan_interval_minutes": scan_interval_minutes,
        "totals": {
            "open": open_total,
            "companies": len(comp),
            "companies_hiring": len(comp_open),
            "new_today": new_today, "new_7d": new_7d, "new_30d": new_30d, "closed_7d": closed_7d,
            "remote_share": _pct(modes["remote"], open_total),
        },
        "daily": [{"day": (daily_from + timedelta(days=i)).isoformat(),
                   "new": daily_new[daily_from + timedelta(days=i)],
                   "closed": daily_closed[daily_from + timedelta(days=i)]} for i in range(DAILY_DAYS)],
        "heatmap": {"days": HEATMAP_DAYS, "total": heat_total, "cells": heat},   # [monday..sunday][hour 0..23]
        "lifetime": lifetime,
        "roles": _ranked(roles, role_labels),
        "seniority": _ranked(seniority, sen_labels,
                             order=["intern", "junior", "middle", "senior", "lead", "unspecified"]),
        "work_modes": _ranked(modes, {"remote": "Удалённо", "hybrid": "Гибрид", "onsite": "Офис",
                                      "unknown": "Не указано"}, order=["remote", "hybrid", "onsite", "unknown"]),
        "cities": _ranked(city_count, city_labels),
        "tech": [{"name": name, "count": n, "share": _pct(n, open_total)} for name, n in tech.most_common(TOP_TECH)],
        "companies": [{"name": comp[cid]["name"], "domain": comp[cid].get("domain"), "open": comp_open[cid],
                       "new_7d": comp_new7[cid], "new_30d": comp_new30[cid]} for cid in top],
        "hot_companies": [{"name": comp[cid]["name"], "new_30d": comp_new30[cid]} for cid in hot],
        "latest": [{"title": v["title"], "company": comp[v["company_id"]]["name"], "location": v.get("location"),
                    "work_mode": work_mode(v), "url": v["url"], "vacancy_id": v.get("vacancy_id"),
                    "first_seen_at": v["first_seen_at"].isoformat() if v.get("first_seen_at") else None}
                   for v in latest],
    }


PUBLIC_STATS_SQL = """
SELECT v.id AS vacancy_id, v.company_id, v.title, v.location, v.work_mode, v.url, v.first_seen_at,
       v.first_seen_at AT TIME ZONE 'Asia/Nicosia' AS seen_local,
       v.closed_at AT TIME ZONE 'Asia/Nicosia' AS closed_local,
       f.vacancy_id IS NOT NULL AS fresh,
       CASE WHEN v.closed_at IS NULL THEN left(ver.description, 8000) END AS description
FROM vacancies v
-- baseline events are inserted already notified, in the same transaction: notified_at = created_at
LEFT JOIN (SELECT DISTINCT vacancy_id FROM vacancy_events
           WHERE type = 'new' AND notified_at IS DISTINCT FROM created_at) f ON f.vacancy_id = v.id
LEFT JOIN vacancy_versions ver ON ver.vacancy_id = v.id AND ver.valid_to IS NULL
WHERE v.closed_at IS NULL OR v.closed_at > now() - interval '120 days'
"""


async def collect_public_stats(pool, scan_interval_minutes: int = 30, link_secret: str = "",
                               site_url: str = "https://kvak.me") -> dict:
    """Run the queries on an asyncpg pool and build the stats. With link_secret the latest vacancies get
    tracked links (kvak_common.links), so clicks from the landing page are counted too."""
    async with pool.acquire() as conn:
        companies = await conn.fetch("SELECT id, name, city, domain FROM companies WHERE status <> 'disabled'")
        vacancies = await conn.fetch(PUBLIC_STATS_SQL)
        now_local = await conn.fetchval("SELECT (now() AT TIME ZONE 'Asia/Nicosia')::timestamp")
        last_scan_at = await conn.fetchval("SELECT max(finished_at) FROM scan_runs")
    stats = build_public_stats([dict(v) for v in vacancies], [dict(c) for c in companies], now_local,
                               last_scan_at=last_scan_at, scan_interval_minutes=scan_interval_minutes)
    for item in stats["latest"]:
        item["url"] = tracked_url(item.pop("vacancy_id", None), item["url"], link_secret, site_url)
    return stats
