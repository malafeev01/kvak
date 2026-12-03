import asyncio
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator

from kvak_common import broker
from kvak_common.config import get_settings
from kvak_common.db import create_pool
from kvak_common.logging_setup import setup_logging
from kvak_common.models import SUPPORTED_ATS
from kvak_common.public_stats import collect_public_stats
from kvak_common.runs import NoCompanies, RunAlreadyActive, start_run

settings = get_settings()
setup_logging("api", settings.log_level)
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await create_pool(settings, max_size=5)
    app.state.connection = await broker.connect(settings)
    app.state.channel = await app.state.connection.channel()
    await broker.declare_topology(app.state.channel, settings)
    yield
    await app.state.connection.close()
    await app.state.pool.close()


app = FastAPI(title="Kvak", version="0.2.0", lifespan=lifespan)

# In production the landing page reads a static stats.json that deploy/publish_stats.sh uploads to S3; this endpoint
# serves the same data for local development (PUBLIC_CORS_ORIGINS = the local dev server). Only GET is allowed
# cross-origin, so the admin endpoints (POST /runs, POST /companies) cannot be called from another site.
_cors_origins = [o.strip() for o in os.environ.get("PUBLIC_CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_methods=["GET"], allow_headers=[])

PUBLIC_STATS_TTL = int(os.environ.get("PUBLIC_STATS_TTL_SECONDS", "300"))
_stats_cache: dict = {"at": 0.0, "data": None}
_stats_lock = asyncio.Lock()


class CompanyIn(BaseModel):
    name: str
    ats_type: str
    board_token: str
    ats_region: Literal["global", "eu"] = "global"
    careers_url: Optional[str] = None
    domain: Optional[str] = None
    city: Optional[str] = None

    @field_validator("ats_type")
    @classmethod
    def _known_ats(cls, v: str) -> str:
        if v not in SUPPORTED_ATS:
            raise ValueError(f"ats_type must be one of: {', '.join(SUPPORTED_ATS)}")
        return v

    @field_validator("board_token")
    @classmethod
    def _safe_token(cls, v: str) -> str:
        # the token ends up in URLs and host names: reject anything that could redirect a request
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", v):
            raise ValueError("board_token may contain only letters, digits, '.', '_' and '-'")
        return v


def _pool(request: Request):
    return request.app.state.pool


@app.get("/health")
async def health(request: Request):
    await _pool(request).fetchval("SELECT 1")
    return {"status": "ok"}


@app.get("/companies")
async def list_companies(request: Request):
    rows = await _pool(request).fetch(
        """SELECT id, name, ats_type, ats_region, board_token, domain, city, status,
                  last_ok_at, last_count FROM companies ORDER BY name""")
    return [dict(r) for r in rows]


@app.post("/companies", status_code=201)
async def add_company(body: CompanyIn, request: Request):
    row = await _pool(request).fetchrow(
        """INSERT INTO companies (name, ats_type, ats_region, board_token, careers_url, domain, city)
           VALUES ($1,$2,$3,$4,$5,$6,$7)
           ON CONFLICT (ats_type, ats_region, board_token) DO NOTHING
           RETURNING id, name, ats_type, ats_region, board_token""",
        body.name, body.ats_type, body.ats_region, body.board_token, body.careers_url, body.domain, body.city)
    if row is None:
        raise HTTPException(409, "company with this ats_type/ats_region/board_token already exists")
    return dict(row)


@app.get("/vacancies")
async def list_vacancies(request: Request, company_id: Optional[int] = None, q: Optional[str] = None,
                         work_mode: Optional[str] = None, open_only: bool = True,
                         limit: int = Query(50, ge=1, le=200)):
    conds: list[str] = []
    args: list = []

    def add(sql: str, value) -> None:
        args.append(value)
        conds.append(sql.replace("?", f"${len(args)}"))

    if company_id is not None:
        add("v.company_id = ?", company_id)
    if q:
        add("(v.title ILIKE ? OR ver.description ILIKE ?)", f"%{q}%")
    if work_mode:
        add("v.work_mode = ?", work_mode)
    if open_only:
        conds.append("v.closed_at IS NULL")
    where = f"WHERE {' AND '.join(conds)}" if conds else ""
    args.append(limit)
    rows = await _pool(request).fetch(
        f"""SELECT v.id, c.name AS company, v.title, v.location, v.work_mode, v.department, v.url,
                   v.posted_at, v.first_seen_at, v.closed_at
            FROM vacancies v
            JOIN companies c ON c.id = v.company_id
            LEFT JOIN vacancy_versions ver ON ver.vacancy_id = v.id AND ver.valid_to IS NULL
            {where}
            ORDER BY v.first_seen_at DESC
            LIMIT ${len(args)}""", *args)
    return [dict(r) for r in rows]


@app.get("/vacancies/{vacancy_id}/history")
async def vacancy_history(vacancy_id: int, request: Request):
    versions = await _pool(request).fetch(
        """SELECT id, valid_from, valid_to, title, location, work_mode, description
           FROM vacancy_versions WHERE vacancy_id = $1 ORDER BY valid_from""", vacancy_id)
    events = await _pool(request).fetch(
        "SELECT type, created_at FROM vacancy_events WHERE vacancy_id = $1 ORDER BY created_at", vacancy_id)
    if not versions and not events:
        raise HTTPException(404, "vacancy not found")
    return {"versions": [dict(v) for v in versions], "events": [dict(e) for e in events]}


@app.get("/companies/{company_id}/stats")
async def company_stats(company_id: int, request: Request, days: int = Query(90, ge=1, le=730)):
    rows = await _pool(request).fetch(
        """SELECT day, open_count, new_count, closed_count FROM company_daily_stats
           WHERE company_id = $1 AND day >= current_date - $2::int ORDER BY day""", company_id, days)
    return [dict(r) for r in rows]


@app.get("/runs")
async def list_runs(request: Request, limit: int = Query(20, ge=1, le=100)):
    rows = await _pool(request).fetch(
        """SELECT r.id::text AS id, r.status, r.started_at, r.finished_at, r.total, r.notified_at,
                  count(*) FILTER (WHERE i.status = 'done') AS done,
                  count(*) FILTER (WHERE i.status = 'failed') AS failed,
                  count(*) FILTER (WHERE i.status = 'pending') AS pending
           FROM scan_runs r LEFT JOIN scan_run_items i ON i.run_id = r.id
           GROUP BY r.id ORDER BY r.started_at DESC LIMIT $1""", limit)
    return [dict(r) for r in rows]


@app.get("/runs/{run_id}")
async def get_run(run_id: uuid.UUID, request: Request):
    run = await _pool(request).fetchrow(
        "SELECT id::text AS id, status, started_at, finished_at, total, notified_at FROM scan_runs WHERE id = $1",
        str(run_id))
    if run is None:
        raise HTTPException(404, "run not found")
    items = await _pool(request).fetch(
        """SELECT c.name AS company, i.status, i.attempts, i.error, i.vacancies_seen, i.new_count, i.closed_count
           FROM scan_run_items i JOIN companies c ON c.id = i.company_id
           WHERE i.run_id = $1 ORDER BY c.name""", str(run_id))
    return {**dict(run), "items": [dict(i) for i in items]}


@app.post("/runs", status_code=202)
async def trigger_run(request: Request):
    try:
        run_id, total = await start_run(_pool(request), request.app.state.channel,
                                        timeout_minutes=settings.run_timeout_minutes)
    except RunAlreadyActive:
        raise HTTPException(409, "a run is already in progress")
    except NoCompanies:
        raise HTTPException(400, "no companies yet: POST /companies or run `make seed`")
    return {"run_id": run_id, "companies": total}


@app.get("/public/stats")
async def public_stats(request: Request, response: Response):
    """Aggregates for the landing page: relevant vacancies only, nothing about subscribers. Cached in memory."""
    async with _stats_lock:
        if _stats_cache["data"] is None or time.monotonic() - _stats_cache["at"] > PUBLIC_STATS_TTL:
            _stats_cache["data"] = await collect_public_stats(_pool(request), settings.scan_interval_minutes,
                                                             settings.link_secret, settings.site_url)
            _stats_cache["at"] = time.monotonic()
    response.headers["Cache-Control"] = f"public, max-age={min(PUBLIC_STATS_TTL, 300)}"
    return _stats_cache["data"]
