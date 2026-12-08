"""Repeatable local load scenario for the mock timetable workflow."""

from collections.abc import Callable
from typing import Any

from locust import HttpUser, between, task

from taip.application.workflow import MOCK_DEMO_PROMPT


class MockWorkflowUser(HttpUser):
    wait_time = between(0.5, 1.0)

    def on_start(self) -> None:
        self.session_id: str | None = None
        self.model_ids: tuple[str, ...] = ()
        self.completed_model_ids: set[str] = set()

        created = self._request_json(
            "POST",
            "/api/sessions",
            name="POST /api/sessions",
            expected_status=201,
            json_body={"prompt": MOCK_DEMO_PROMPT},
            validate=lambda payload: (
                isinstance(payload.get("session_id"), str)
                and bool(payload.get("session_id"))
                and isinstance(payload.get("models"), dict)
                and bool(payload["models"])
            ),
        )
        if created is not None:
            self.session_id = created["session_id"]
            self.model_ids = tuple(created["models"])

    @staticmethod
    def _workspace_has_status(
        payload: dict[str, Any], model_id: str, expected_status: str
    ) -> bool:
        models = payload.get("models")
        workspace = models.get(model_id) if isinstance(models, dict) else None
        return isinstance(workspace, dict) and workspace.get("status") == expected_status

    def _run_model_workflow(self, session_id: str, model_id: str) -> bool:
        model_path = f"/api/sessions/{session_id}/models/{model_id}"
        extracted = self._request_json(
            "POST",
            f"/api/sessions/{session_id}/extract",
            name="POST /api/sessions/:id/extract",
            expected_status=200,
            json_body={"model_ids": [model_id]},
            validate=lambda payload: self._workspace_has_status(
                payload, model_id, "DRAFT"
            ),
        )
        if extracted is None:
            return False

        confirmed = self._request_json(
            "POST",
            f"{model_path}/confirm?session_view=true",
            name="POST /api/sessions/:id/models/:model/confirm",
            expected_status=200,
            validate=lambda payload: self._workspace_has_status(
                payload, model_id, "CONFIRMED"
            ),
        )
        if confirmed is None:
            return False

        solved = self._request_json(
            "POST",
            f"{model_path}/solve?session_view=true",
            name="POST /api/sessions/:id/models/:model/solve",
            expected_status=200,
            validate=lambda payload: self._workspace_has_status(
                payload, model_id, "COMPLETED"
            ),
        )
        if solved is None:
            return False

        verified = self._request_json(
            "POST",
            f"{model_path}/verify?session_view=true",
            name="POST /api/sessions/:id/models/:model/verify",
            expected_status=200,
            validate=lambda payload: (
                self._workspace_has_status(payload, model_id, "COMPLETED")
                and payload["models"][model_id]["verification"]["status"]
                == "verified"
            ),
        )
        return verified is not None

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        name: str,
        expected_status: int,
        json_body: dict[str, Any] | None = None,
        validate: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any] | None:
        with self.client.request(
            method,
            path,
            name=name,
            json=json_body,
            catch_response=True,
        ) as response:
            if response.status_code != expected_status:
                response.failure(
                    f"Expected HTTP {expected_status}, got {response.status_code}"
                )
                return None
            try:
                payload = response.json()
            except ValueError:
                response.failure("Response body was not valid JSON")
                return None
            if not isinstance(payload, dict) or (
                validate is not None and not validate(payload)
            ):
                response.failure("Response did not contain the expected workflow state")
                return None
            return payload

    @task
    def complete_mock_workflow(self) -> None:
        if self.session_id is None:
            return

        model_id = next(
            (
                item for item in self.model_ids
                if item not in self.completed_model_ids
            ),
            None,
        )
        if model_id is not None:
            if self._run_model_workflow(self.session_id, model_id):
                self.completed_model_ids.add(model_id)
            return

        self._request_json(
            "GET",
            f"/api/sessions/{self.session_id}/compare",
            name="GET /api/sessions/:id/compare",
            expected_status=200,
            validate=lambda payload: payload.get("session_id") == self.session_id,
        )
