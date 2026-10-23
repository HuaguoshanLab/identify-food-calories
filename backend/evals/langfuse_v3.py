"""Small public-API adapter for the repository's pinned Langfuse 3.63 server.

The installed 4.x SDK requires organization/media fields absent from 3.x
Dataset responses. Keep 3.x response validation separate; never invent them.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from evals.contracts import ContractError


class RemoteDataset(BaseModel):
    id: str
    project_id: str = Field(alias="projectId")


class RemoteRunItem(BaseModel):
    dataset_item_id: str = Field(alias="datasetItemId")


class RemoteRun(BaseModel):
    dataset_run_items: list[RemoteRunItem] = Field(alias="datasetRunItems")


class Langfuse3DatasetClient:
    def __init__(self, *, http_client: httpx.Client | None = None, tracing: Any = None):
        base = os.environ.get("LANGFUSE_BASE_URL", "").rstrip("/")
        public = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
        secret = os.environ.get("LANGFUSE_SECRET_KEY", "")
        if not base or not public or not secret:
            raise ContractError(
                "Langfuse endpoint and project credentials are required"
            )
        self.http = http_client or httpx.Client(
            base_url=base, auth=(public, secret), timeout=20, trust_env=False
        )
        if tracing is None:
            from langfuse import Langfuse

            tracing = Langfuse(public_key=public, secret_key=secret, base_url=base)
        self.tracing = tracing
        self.api = SimpleNamespace(
            dataset_run_items=SimpleNamespace(create=self._create_run_item)
        )

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        response = self.http.request(method, path, json=payload)
        if not response.is_success:
            raise ContractError(
                f"Langfuse Dataset API returned HTTP {response.status_code}"
            )
        return response.json()

    def auth_check(self) -> bool:
        self._request("GET", "/api/public/datasets?limit=1")
        return True

    def create_dataset(self, **value):
        return RemoteDataset.model_validate(
            self._request("POST", "/api/public/datasets", value)
        )

    def create_dataset_item(self, *, dataset_name, expected_output, **value):
        return self._request(
            "POST",
            "/api/public/dataset-items",
            {"datasetName": dataset_name, "expectedOutput": expected_output, **value},
        )

    def _create_run_item(
        self,
        *,
        run_name,
        dataset_item_id,
        trace_id,
        observation_id,
        run_description,
        metadata,
    ):
        payload = {
            "runName": run_name,
            "datasetItemId": dataset_item_id,
            "traceId": trace_id,
            "observationId": observation_id,
            "runDescription": run_description,
            "metadata": metadata,
        }
        value = self._request("POST", "/api/public/dataset-run-items", payload)
        if not isinstance(value.get("datasetRunId"), str):
            raise ContractError("Langfuse run identity is missing")
        return SimpleNamespace(dataset_run_id=value["datasetRunId"])

    def get_dataset_run(self, *, dataset_name, run_name):
        path = (
            "/api/public/datasets/"
            + quote(dataset_name, safe="")
            + "/runs/"
            + quote(run_name, safe="")
        )
        return RemoteRun.model_validate(self._request("GET", path))

    def start_as_current_observation(self, **kwargs):
        return self.tracing.start_as_current_observation(**kwargs)

    def create_score(self, **kwargs):
        self.tracing.create_score(**kwargs)

    def flush(self):
        self.tracing.flush()

    def close(self):
        self.tracing.flush()
        self.http.close()
