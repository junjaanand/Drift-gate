from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


class Clock(Protocol):
    def now(self) -> datetime: ...


class QueuePort(Protocol):
    async def enqueue_event(self, event_id: UUID) -> None: ...


class LLMClient(Protocol):
    async def generate_structured(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]: ...


class GitHubPort(Protocol):
    async def open_pr(
        self,
        *,
        branch: str,
        title: str,
        body: str,
        files: dict[str, str],
    ) -> str: ...


class DocFetcher(Protocol):
    async def fetch(self, url: str) -> str: ...
