"""Broker message contracts (stdlib only).

Rule: only add optional fields; never remove or rename, so old and new
services can run side by side during a deploy.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass

SCAN_COMPANY_QUEUE = "scan.company"
SCAN_COMPANY_RETRY_QUEUE = "scan.company.retry"
SCAN_COMPANY_DLQ = "scan.company.dlq"
RUN_COMPLETED_QUEUE = "scan.run.completed"
RUN_COMPLETED_DLQ = "scan.run.completed.dlq"


class InvalidMessage(ValueError):
    """Malformed message: retrying will not help, send it to the dead-letter queue."""


def _load(data: bytes) -> dict:
    try:
        obj = json.loads(data)
    except (ValueError, TypeError) as e:
        raise InvalidMessage(f"not valid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise InvalidMessage("message must be a JSON object")
    return obj


def _run_id(obj: dict) -> str:
    try:
        return str(uuid.UUID(str(obj["run_id"])))
    except (KeyError, ValueError) as e:
        raise InvalidMessage(f"bad or missing run_id: {e}") from e


@dataclass(frozen=True)
class ScanCompany:
    run_id: str
    company_id: int
    schema: int = 1

    def to_bytes(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    @classmethod
    def from_bytes(cls, data: bytes) -> "ScanCompany":
        obj = _load(data)
        cid = obj.get("company_id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            raise InvalidMessage("company_id must be an integer")
        return cls(run_id=_run_id(obj), company_id=cid)


@dataclass(frozen=True)
class RunCompleted:
    run_id: str
    schema: int = 1

    def to_bytes(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    @classmethod
    def from_bytes(cls, data: bytes) -> "RunCompleted":
        return cls(run_id=_run_id(_load(data)))
