"""Runtime configuration: environment variables, falling back to the active azd environment."""

import json
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
GOLDEN = ROOT / "evals" / "golden"


def _azd_values() -> dict:
    config = ROOT / ".azure" / "config.json"
    if not config.exists():
        return {}
    env = json.loads(config.read_text())["defaultEnvironment"]
    return dotenv_values(ROOT / ".azure" / env / ".env")


@dataclass(frozen=True)
class Settings:
    subscription_id: str
    storage_account: str
    search_endpoint: str
    foundry_endpoint: str
    foundry_openai_endpoint: str
    project_endpoint: str
    chat_deployment: str
    embedding_deployment: str
    decision_deployment: str
    function_app: str
    resource_group: str
    appinsights_connection_string: str
    log_analytics_workspace_id: str
    retrieval_backend: str
    reference_search_index: str
    draft_search_index: str
    max_retrieval_iterations: int
    max_claim_seconds: int
    max_attempts: int
    enable_sensitive_telemetry: bool

    @property
    def table_endpoint(self) -> str:
        return f"https://{self.storage_account}.table.core.windows.net"

    @property
    def queue_endpoint(self) -> str:
        return f"https://{self.storage_account}.queue.core.windows.net"

    @property
    def blob_endpoint(self) -> str:
        return f"https://{self.storage_account}.blob.core.windows.net"


@cache
def settings() -> Settings:
    values = {**_azd_values(), **os.environ}
    get = lambda key, default="": values.get(key) or default  # noqa: E731
    return Settings(
        subscription_id=get("AZURE_SUBSCRIPTION_ID"),
        storage_account=get("STORAGE_ACCOUNT"),
        search_endpoint=get("SEARCH_ENDPOINT"),
        foundry_endpoint=get("FOUNDRY_ENDPOINT").rstrip("/"),
        foundry_openai_endpoint=get("FOUNDRY_OPENAI_ENDPOINT"),
        project_endpoint=get("FOUNDRY_PROJECT_ENDPOINT"),
        chat_deployment=get("CHAT_DEPLOYMENT"),
        embedding_deployment=get("EMBEDDING_DEPLOYMENT"),
        decision_deployment=get("DECISION_DEPLOYMENT"),
        function_app=get("FUNCTION_APP"),
        resource_group=get("AZURE_RESOURCE_GROUP"),
        appinsights_connection_string=get("APPLICATIONINSIGHTS_CONNECTION_STRING"),
        log_analytics_workspace_id=get("LOG_ANALYTICS_WORKSPACE_ID"),
        retrieval_backend=get("RETRIEVAL_BACKEND", "foundry-iq"),
        reference_search_index=get("REFERENCE_SEARCH_INDEX", "northstar-reference"),
        draft_search_index=get("DRAFT_SEARCH_INDEX", "northstar-draft"),
        max_retrieval_iterations=int(get("MAX_RETRIEVAL_ITERATIONS", "3")),
        max_claim_seconds=int(get("MAX_CLAIM_SECONDS", "180")),
        max_attempts=int(get("MAX_ATTEMPTS", "3")),
        enable_sensitive_telemetry=get("ENABLE_SENSITIVE_TELEMETRY", "false").lower() == "true",
    )
