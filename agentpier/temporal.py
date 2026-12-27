"""A workflow owns dispatch and waits for durable terminal status. No business input in history."""

import asyncio
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.worker import Worker


@workflow.defn
class Dispatch:
    @workflow.run
    async def run(self, rid: str) -> str:
        for _ in range(500):
            state = await workflow.execute_activity(
                "agentpier.advance", rid, start_to_close_timeout=timedelta(seconds=15)
            )
            if state in ("failed", "succeeded"):
                return state
            await workflow.sleep(1)
        workflow.continue_as_new(rid)


class Bridge:
    def __init__(self, db, client, queue):
        self.db, self.client, self.queue = db, client, queue

    @activity.defn(name="agentpier.advance")
    async def advance(self, rid: str) -> str:
        return await asyncio.to_thread(self.db.advance, rid)

    async def send(self):
        for rid in await asyncio.to_thread(self.db.pending):
            try:
                await self.client.start_workflow(
                    Dispatch.run,
                    rid,
                    id="agentpier-" + rid,
                    task_queue=self.queue,
                    id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                )
            except WorkflowAlreadyStartedError:
                pass


async def serve(db, endpoint, queue):
    client = await Client.connect(endpoint)
    bridge = Bridge(db, client, queue)
    async with Worker(
        client, task_queue=queue, workflows=[Dispatch], activities=[bridge.advance]
    ):
        while True:
            await bridge.send()
            await asyncio.sleep(1)
