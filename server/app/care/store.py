"""Where cases and handovers go: the agent console reads them, and on AWS they are durable.

- MemoryStore: local runs and tests.
- AwsStore: cases and handovers in DynamoDB, and each handover also on an SQS queue (the contact-centre routing
  system, or a Lambda, consumes it). The console still gets live updates from the in-process broadcaster; with more
  than one task the console would read DynamoDB and a stream instead (see docs/architecture.md).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Protocol

from loguru import logger

from app.care.handover import Handover


class Store(Protocol):
    async def save_case(self, case: dict[str, Any]) -> None: ...
    async def save_handover(self, handover: Handover) -> None: ...
    async def list_handovers(self) -> list[Handover]: ...
    async def get_handover(self, handover_id: str) -> Handover | None: ...
    async def claim_handover(self, handover_id: str, agent: str) -> Handover | None: ...
    def subscribe(self) -> asyncio.Queue: ...
    def unsubscribe(self, q: asyncio.Queue) -> None: ...


class Broadcaster:
    def __init__(self):
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, event: dict) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning("console subscriber is not keeping up; dropping an event")


class MemoryStore(Broadcaster):
    def __init__(self):
        super().__init__()
        self.cases: dict[str, dict] = {}
        self.handovers: dict[str, Handover] = {}

    async def save_case(self, case: dict[str, Any]) -> None:
        self.cases[case["id"]] = case

    async def save_handover(self, handover: Handover) -> None:
        self.handovers[handover.id] = handover
        self.publish({"type": "handover", "handover": handover.model_dump()})

    async def list_handovers(self) -> list[Handover]:
        return sorted(self.handovers.values(), key=lambda h: h.created_at, reverse=True)

    async def get_handover(self, handover_id: str) -> Handover | None:
        return self.handovers.get(handover_id)

    async def claim_handover(self, handover_id: str, agent: str) -> Handover | None:
        h = self.handovers.get(handover_id)
        if h is None:
            return None
        if h.status == "waiting":
            h.status, h.claimed_by = "claimed", agent
            await self.save_handover(h)
        return h


class AwsStore(MemoryStore):
    """MemoryStore plus durable writes to DynamoDB and SQS (boto3 calls run in a thread)."""

    def __init__(self, *, table: str, queue_url: str | None, region: str, retention_days: int = 90,
                 client_factory=None):
        super().__init__()
        self._retention_s = retention_days * 86400
        import boto3  # only needed on AWS

        factory = client_factory or (lambda svc: boto3.client(svc, region_name=region))
        self._ddb = factory("dynamodb")
        self._sqs = factory("sqs") if queue_url else None
        self._table = table
        self._queue_url = queue_url

    def _expiry(self) -> int:
        """DynamoDB TTL: transcripts and cases are deleted after the retention period."""
        return int(time.time()) + self._retention_s

    async def save_case(self, case: dict[str, Any]) -> None:
        await super().save_case(case)
        await asyncio.to_thread(self._ddb.put_item, TableName=self._table, Item={
            "pk": {"S": f"CASE#{case['id']}"}, "sk": {"S": "CASE"}, "body": {"S": json.dumps(case, default=str)},
            "expires_at": {"N": str(self._expiry())}})

    async def save_handover(self, handover: Handover) -> None:
        await super().save_handover(handover)
        body = handover.model_dump_json()
        await asyncio.to_thread(self._ddb.put_item, TableName=self._table, Item={
            "pk": {"S": f"HANDOVER#{handover.id}"}, "sk": {"S": handover.status}, "priority": {"S": handover.priority},
            "created_at": {"S": handover.created_at}, "body": {"S": body}, "expires_at": {"N": str(self._expiry())}})
        if self._sqs is not None and handover.status == "waiting":
            await asyncio.to_thread(self._sqs.send_message, QueueUrl=self._queue_url, MessageBody=body,
                                    MessageAttributes={"priority": {"DataType": "String",
                                                                    "StringValue": handover.priority}})


def make_store(settings) -> Store:
    if settings.store_backend == "aws":
        return AwsStore(table=settings.dynamodb_table, queue_url=settings.handover_queue_url,
                        region=settings.aws_region, retention_days=settings.retention_days)
    return MemoryStore()
