"""Assurance ledger (Azure Table Storage) and work queue (Azure Queue Storage).

Tables are the source of truth for completeness; the queue only distributes work.
"""

import json
from datetime import UTC, datetime
from functools import cache

from azure.core.exceptions import ResourceNotFoundError
from azure.data.tables import TableServiceClient, UpdateMode
from azure.identity import DefaultAzureCredential
from azure.storage.queue import QueueClient

from .config import settings

QUEUE = "claim-verification"
POISON_QUEUE = "claim-verification-poison"

PENDING, RUNNING, COMPLETED, FAILED = "Pending", "Running", "Completed", "Failed"
TERMINAL = {COMPLETED, FAILED}


def now() -> str:
    return datetime.now(UTC).isoformat()


@cache
def _credential():
    return DefaultAzureCredential()


@cache
def _tables() -> TableServiceClient:
    return TableServiceClient(settings().table_endpoint, credential=_credential())


def table(name: str):
    return _tables().get_table_client(name)


def queue(name: str = QUEUE) -> QueueClient:
    return QueueClient(settings().queue_endpoint, name, credential=_credential())


def _encode(entity: dict) -> dict:
    """Table Storage holds scalars only; store lists/dicts as JSON."""
    return {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in entity.items() if v is not None}


def _decode(entity) -> dict:
    out = {}
    for key, value in dict(entity).items():
        if isinstance(value, str) and value[:1] in "[{":
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        out[key] = value
    return out


def upsert(table_name: str, entity: dict) -> None:
    table(table_name).upsert_entity(_encode({**entity, "updated_at": now()}), mode=UpdateMode.MERGE)


def get(table_name: str, partition: str, row: str) -> dict:
    return _decode(table(table_name).get_entity(partition, row))


def rows(table_name: str, partition: str) -> list[dict]:
    entities = table(table_name).query_entities("PartitionKey eq @pk", parameters={"pk": partition})
    return [_decode(e) for e in entities]


# ---- review run manifest ----

def save_run(run_id: str, **fields) -> None:
    upsert("runs", {"PartitionKey": "run", "RowKey": run_id, **fields})


def get_run(run_id: str) -> dict:
    return get("runs", "run", run_id)


def list_runs() -> list[dict]:
    return sorted(rows("runs", "run"), key=lambda r: r.get("started_at", ""), reverse=True)


# ---- draft index lock: one active review at a time ----

PREPARING = "Preparing"


def acquire_draft_lock(run_id: str, max_age_minutes: int = 120) -> str | None:
    """Take the draft index for `run_id`. Returns None on success, otherwise the run id holding it.
    A lock is ignored when its run is no longer active or the lock is older than `max_age_minutes`."""
    try:
        held = get("runs", "lock", "draft-index")
    except ResourceNotFoundError:
        held = {}
    holder = held.get("run_id")
    if holder and holder != run_id:
        try:
            active = get_run(holder).get("status") in {PREPARING, RUNNING}
        except ResourceNotFoundError:
            active = False
        age = datetime.now(UTC) - datetime.fromisoformat(held["acquired_at"])
        if active and age.total_seconds() < max_age_minutes * 60:
            return holder
    upsert("runs", {"PartitionKey": "lock", "RowKey": "draft-index", "run_id": run_id, "acquired_at": now()})
    return None


def release_draft_lock(run_id: str | None = None) -> None:
    """Release the lock (only if `run_id` holds it, when given). The draft index itself is kept for inspection."""
    try:
        held = get("runs", "lock", "draft-index")
    except ResourceNotFoundError:
        return
    if run_id is None or held.get("run_id") == run_id:
        table("runs").delete_entity("lock", "draft-index")


# ---- claims ----

def save_claim(run_id: str, claim: dict) -> None:
    upsert("claims", {"PartitionKey": run_id, "RowKey": claim["claim_id"], **claim})


def claims(run_id: str) -> list[dict]:
    return sorted(rows("claims", run_id), key=lambda c: c["RowKey"])


def claim(run_id: str, claim_id: str) -> dict:
    return get("claims", run_id, claim_id)


# ---- findings ----

def save_finding(run_id: str, finding: dict) -> None:
    upsert("findings", {"PartitionKey": run_id, "RowKey": finding["finding_id"], **finding})


def findings(run_id: str) -> list[dict]:
    return sorted(rows("findings", run_id), key=lambda f: f["RowKey"])


# ---- queue ----

def enqueue(run_id: str, claim_id: str, trace_context: dict) -> None:
    """Lightweight message: identifiers and trace context only."""
    queue().send_message(json.dumps({"run_id": run_id, "claim_id": claim_id, "trace": trace_context}))
