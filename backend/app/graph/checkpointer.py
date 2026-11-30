from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import make_url

from app.graph.state import ResearchState
from app.graph.workflow import thread_config


class WorkflowBusy(ValueError):
    pass


@dataclass(frozen=True)
class PostgresWorkflowStore:
    saver: AsyncPostgresSaver
    control: AsyncConnection
    connection_info: str = field(repr=False)

    async def setup(self) -> None:
        async with self.exclusive(UUID(int=0)):
            await self.saver.setup()
            await self.control.execute(
                "CREATE TABLE IF NOT EXISTS thinkmesh_workflow_cancellations "
                "(research_id uuid PRIMARY KEY, requested_at timestamptz NOT NULL DEFAULT now())"
            )

    @asynccontextmanager
    async def exclusive(self, research_id: UUID) -> AsyncIterator[None]:
        lock_key = f"thinkmesh:workflow:{research_id}"
        async with await AsyncConnection.connect(self.connection_info, autocommit=True) as lock:
            query = await lock.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (lock_key,)
            )
            row = await query.fetchone()
            if not row or not row[0]:
                raise WorkflowBusy("Research run is already active. Try again after it stops.")
            yield

    async def read(self, research_id: UUID, user_id: UUID) -> ResearchState:
        checkpoint = await self.saver.aget(thread_config(research_id))
        values = checkpoint["channel_values"] if checkpoint else {}
        if values.get("user_id") != str(user_id):
            raise ValueError("Research checkpoint not found.")
        return values

    async def request_cancel(self, research_id: UUID, user_id: UUID) -> bool:
        state = await self.read(research_id, user_id)
        if state["workflow_status"] != "running":
            return False
        await self.control.execute(
            "INSERT INTO thinkmesh_workflow_cancellations (research_id) VALUES (%s) "
            "ON CONFLICT DO NOTHING",
            (research_id,),
        )
        return True

    async def is_cancelled(self, research_id: str) -> bool:
        cursor = await self.control.execute(
            "SELECT 1 FROM thinkmesh_workflow_cancellations WHERE research_id = %s",
            (UUID(research_id),),
        )
        return await cursor.fetchone() is not None


@asynccontextmanager
async def postgres_store(database_url: str) -> AsyncIterator[PostgresWorkflowStore]:
    if not database_url:
        raise ValueError("Set DATABASE_URL before starting a research workflow.")
    url = make_url(database_url).set(drivername="postgresql")
    connection_info = make_conninfo(url.render_as_string(hide_password=False), connect_timeout=5)
    async with AsyncPostgresSaver.from_conn_string(connection_info) as saver:
        async with await AsyncConnection.connect(connection_info, autocommit=True) as control:
            yield PostgresWorkflowStore(saver, control, connection_info)
