"""Cloud Tasks adapter for asynchronous document processing."""

from __future__ import annotations

import json

from google.cloud import tasks_v2

from market_intelligence.shared.config import Settings


class CloudTaskQueue:
    def __init__(self, settings: Settings) -> None:
        settings.validate_submission()
        self.settings = settings
        self.client = tasks_v2.CloudTasksClient()

    def enqueue(self, document_id: str) -> str:
        project_id = self.settings.project_id
        location = self.settings.tasks_location
        queue = self.settings.tasks_queue
        target_url = self.settings.task_target_url
        audience = self.settings.task_oidc_audience
        service_account = self.settings.task_service_account
        if not all((project_id, location, queue, target_url, audience, service_account)):
            raise RuntimeError("Cloud Tasks is missing required configuration.")
        parent = self.client.queue_path(project_id, location, queue)
        task = {
            "http_request": {
                "http_method": tasks_v2.HttpMethod.POST,
                "url": target_url,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"document_id": document_id}).encode("utf-8"),
                "oidc_token": {
                    "service_account_email": service_account,
                    "audience": audience,
                },
            }
        }
        created = self.client.create_task(request={"parent": parent, "task": task})
        return created.name
