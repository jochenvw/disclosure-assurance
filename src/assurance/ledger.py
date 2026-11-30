"""Assurance ledger (Azure Table Storage) and work queue (Azure Queue Storage).

Tables are the source of truth for completeness; the queue only distributes work.
"""

import json
from datetime import UTC, datetime
from functools import cache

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
