"""
FastAPI server — REST API + WebSocket live stream for the Autonomous Agent 24 system.

Endpoints:
  POST   /task              → create & start a task
  GET    /task/{id}         → poll task status
  GET    /task/{id}/logs    → paginated action log
  DELETE /task/{id}         → cancel a running task
  WS     /ws/{id}           → live iteration stream
  GET    /health            → liveness check
  GET    /metrics           → Prometheus metrics
"""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import uuid

import redis.asyncio as aioredis
from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import Counter, Gauge, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from starlette.responses import Response

from agent.core import run_agent
from agent.models import ActionLog, Base, Task, TaskStatus

# ---------------------------------------------------------------------------
# App + infrastructure
# ---------------------------------------------------------------------------
app = FastAPI(
    title="AutonomousAgent24",
    description="24/7 autonomous AI agent powered by Groq Llama 3.3 70B",
    version="1.0.0",
)

engine = create_async_engine(os.environ["POSTGRES_URL"], echo=False, pool_pre_ping=True)
AsyncSessionLocal = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)
redis_client: aioredis.Redis | None = None

# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------
TASKS_CREATED = Counter("agent_tasks_created_total", "Total tasks created")
TASKS_DONE = Counter("agent_tasks_done_total", "Total tasks completed")
TASKS_FAILED = Counter("agent_tasks_failed_total", "Total tasks failed/cancelled")
ACTIVE_TASKS = Gauge("agent_active_tasks", "Currently running tasks")


# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def startup() -> None:
    global redis_client
    # Create DB tables (idempotent)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    redis_client = await aioredis.from_url(
        os.environ["REDIS_URL"], decode_responses=False
    )


@app.on_event("shutdown")
async def shutdown() -> None:
    if redis_client:
        await redis_client.aclose()
    await engine.dispose()


# ---------------------------------------------------------------------------
# Static files (serves index.html)
# ---------------------------------------------------------------------------
app.mount(
    "/static",
    StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")),
    name="static",
)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------
class TaskRequest(BaseModel):
    goal: str


# ---------------------------------------------------------------------------
# Background task runner
# ---------------------------------------------------------------------------
async def run_task_bg(task_id: str) -> None:
    """Run the agent loop in the background. Catches top-level exceptions."""
    ACTIVE_TASKS.inc()
    try:
        async with AsyncSessionLocal() as session:
            task = await session.get(Task, task_id)
            if task is None:
                return
            await run_agent(task, session, redis_client)
            if task.status == TaskStatus.DONE:
                TASKS_DONE.inc()
            else:
                TASKS_FAILED.inc()
    except Exception:
        TASKS_FAILED.inc()
    finally:
        ACTIVE_TASKS.dec()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/health", response_class=PlainTextResponse, tags=["meta"])
async def health() -> str:
    return "ok"


@app.get("/metrics", tags=["meta"])
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/task", tags=["tasks"], status_code=201)
async def create_task(req: TaskRequest, bg: BackgroundTasks) -> dict:
    """Submit a new goal and start the agent."""
    task_id = str(uuid.uuid4())[:8]
    max_hours = int(os.environ.get("MAX_HOURS", 24))
    deadline = datetime.datetime.utcnow() + datetime.timedelta(hours=max_hours)

    async with AsyncSessionLocal() as session:
        task = Task(id=task_id, goal=req.goal, deadline=deadline)
        session.add(task)
        await session.commit()
        await session.refresh(task)

    bg.add_task(run_task_bg, task_id)
    TASKS_CREATED.inc()
    return {
        "task_id": task_id,
        "goal": req.goal,
        "deadline": deadline.isoformat(),
        "stream_url": f"/ws/{task_id}",
    }


@app.get("/task/{task_id}", tags=["tasks"])
async def get_task(task_id: str) -> dict:
    """Poll the current status and result of a task."""
    async with AsyncSessionLocal() as session:
        task = await session.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return {
            "id": task.id,
            "goal": task.goal,
            "status": task.status.value,
            "iteration": task.iteration,
            "result": task.result,
            "error": task.error,
            "deadline": task.deadline.isoformat(),
            "created_at": task.created_at.isoformat(),
        }


@app.get("/task/{task_id}/logs", tags=["tasks"])
async def get_logs(task_id: str, limit: int = 50) -> list[dict]:
    """Retrieve the action log for a task (most recent first, then reversed)."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(ActionLog)
            .where(ActionLog.task_id == task_id)
            .order_by(desc(ActionLog.id))
            .limit(limit)
        )
        logs = result.scalars().all()
        return [
            {
                "iteration": l.iteration,
                "thought": l.thought,
                "action": l.action,
                "action_input": l.action_input,
                "result": l.result,
                "timestamp": l.timestamp.isoformat(),
            }
            for l in reversed(logs)
        ]


@app.get("/tasks", tags=["tasks"])
async def list_tasks(limit: int = 20) -> list[dict]:
    """List the most recently created tasks."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Task).order_by(desc(Task.created_at)).limit(limit)
        )
        tasks = result.scalars().all()
        return [
            {
                "id": t.id,
                "goal": t.goal[:80],
                "status": t.status.value,
                "iteration": t.iteration,
                "created_at": t.created_at.isoformat(),
            }
            for t in tasks
        ]


@app.delete("/task/{task_id}", tags=["tasks"])
async def cancel_task(task_id: str) -> dict:
    """Signal the agent to stop a running task."""
    await redis_client.set(f"cancel:{task_id}", "1", ex=86400)
    return {"cancelled": task_id}


# ---------------------------------------------------------------------------
# WebSocket live stream
# ---------------------------------------------------------------------------
@app.websocket("/ws/{task_id}")
async def websocket_stream(ws: WebSocket, task_id: str) -> None:
    """Stream real-time iteration updates to the browser via Redis pub/sub."""
    await ws.accept()
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(f"task:{task_id}")
    try:
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                data = msg["data"]
                if isinstance(data, bytes):
                    data = data.decode("utf-8")
                await ws.send_text(data)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(f"task:{task_id}")
        await pubsub.aclose()
