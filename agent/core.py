"""
Agent core — full ReAct (Reason + Act) loop powered by Groq Llama 3.3 70B.

Loop:
  1. Build prompt from goal + recent history + semantic memories
  2. Call Groq LLM
  3. Parse Thought / Action / Action Input
  4. Execute tool
  5. Log to DB + Redis pub/sub
  6. Repeat until task_done | timeout | cancelled | max_iterations
"""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import re

import structlog
from groq import Groq
from sqlalchemy.ext.asyncio import AsyncSession

from agent.memory import recall, save_memory
from agent.models import ActionLog, Task, TaskStatus
from agent.tools import TOOL_LIST_TEXT, TOOL_REGISTRY

log = structlog.get_logger()
client = Groq(api_key=os.environ["GROQ_API_KEY"])

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = f"""
You are an autonomous AI agent working independently on a long-running task.
You have access to these tools:

{TOOL_LIST_TEXT}

Each response you give MUST follow this EXACT format — no deviation:

Thought: <your reasoning about what to do next>
Action: <exact tool name from the list above>
Action Input: <input to the tool — plain string or JSON as described>

Rules:
- Never say "I can't" — always try.
- After getting an Observation, continue to the next Thought/Action.
- Call task_done only when the work is truly complete with a full result summary.
- Save important findings with save_note or write_file so you don't forget them.
- Be thorough. Check your work. Iterate.
"""


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------
def build_prompt(
    goal: str,
    history: list[dict],
    memories: list[str],
    iteration: int,
) -> str:
    mem_block = (
        "\n".join(f"- {m}" for m in memories) if memories else "None yet."
    )
    hist_block = ""
    for h in history[-10:]:  # keep last 10 actions to stay within context window
        hist_block += (
            f"\nThought: {h['thought']}\n"
            f"Action: {h['action']}\n"
            f"Action Input: {h['action_input']}\n"
            f"Observation: {h['result']}\n"
        )
    return (
        f"ORIGINAL TASK: {goal}\n"
        f"ITERATION: {iteration}\n\n"
        f"RELEVANT MEMORIES:\n{mem_block}\n\n"
        f"RECENT HISTORY:\n{hist_block}\n\n"
        "Now continue. What is your next Thought, Action, and Action Input?"
    )


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------
def parse_react(text: str, fallback_input: str = "") -> tuple[str, str, str]:
    """Extract (thought, action, action_input) from a raw LLM response."""
    thought_m = re.search(r"Thought:\s*(.+?)(?=Action:|$)", text, re.DOTALL)
    action_m = re.search(r"Action:\s*(.+?)(?=Action Input:|$)", text, re.DOTALL)
    input_m = re.search(r"Action Input:\s*(.+?)$", text, re.DOTALL)

    thought = thought_m.group(1).strip() if thought_m else "No explicit thought."
    action = action_m.group(1).strip() if action_m else "web_search"
    action_input = input_m.group(1).strip() if input_m else fallback_input
    return thought, action, action_input


# ---------------------------------------------------------------------------
# Main agent loop
# ---------------------------------------------------------------------------
async def run_agent(task: Task, session: AsyncSession, redis_client) -> None:
    log.info("agent_start", task_id=task.id, goal=task.goal)

    history: list[dict] = []
    max_iter = int(os.environ.get("MAX_ITERATIONS", 500))
    sleep_sec = int(os.environ.get("AGENT_SLEEP_SECONDS", 15))

    task.status = TaskStatus.RUNNING
    await session.commit()

    for iteration in range(1, max_iter + 1):
        # ---- Deadline guard -------------------------------------------------
        if datetime.datetime.utcnow() > task.deadline:
            task.status = TaskStatus.TIMEOUT
            task.result = "Task timed out after 24 hours."
            await session.commit()
            log.warning("task_timeout", task_id=task.id)
            return

        # ---- Cancellation guard ---------------------------------------------
        flag = await redis_client.get(f"cancel:{task.id}")
        if flag:
            task.status = TaskStatus.CANCELLED
            await session.commit()
            log.info("task_cancelled", task_id=task.id)
            return

        try:
            # ---- Recall semantic memories -----------------------------------
            memories = await recall(session, task.id, task.goal)

            # ---- Build prompt and call LLM ----------------------------------
            prompt = build_prompt(task.goal, history, memories, iteration)
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=1024,
                temperature=0.4,
            )
            raw = response.choices[0].message.content or ""

            # ---- Parse ReAct response ---------------------------------------
            thought, action, action_input = parse_react(raw, fallback_input=task.goal)

            # ---- Execute tool -----------------------------------------------
            tool = TOOL_REGISTRY.get(action)
            if tool:
                try:
                    # write_file expects a dict; everything else takes a string
                    if action == "write_file":
                        inp = json.loads(action_input)
                    else:
                        inp = action_input
                    result: str = tool["fn"](inp)
                except json.JSONDecodeError as exc:
                    result = f"Tool input JSON error: {exc}"
                except Exception as exc:
                    result = f"Tool error: {exc}"
            else:
                result = f"Unknown tool '{action}'. Choose from: {', '.join(TOOL_REGISTRY)}"

            log.info(
                "iteration",
                task_id=task.id,
                i=iteration,
                action=action,
                result_preview=result[:120],
            )

            # ---- Persist action log ----------------------------------------
            al = ActionLog(
                task_id=task.id,
                iteration=iteration,
                thought=thought,
                action=action,
                action_input=action_input,
                result=result,
            )
            session.add(al)

            # ---- Save to semantic memory ------------------------------------
            await save_memory(
                session,
                task.id,
                f"Action:{action} | Result:{result[:300]}",
            )
            await session.commit()

            # ---- Publish live update via Redis pub/sub ----------------------
            await redis_client.publish(
                f"task:{task.id}",
                json.dumps(
                    {
                        "iteration": iteration,
                        "thought": thought,
                        "action": action,
                        "result": result[:300],
                    }
                ),
            )

            # ---- Update in-memory history -----------------------------------
            history.append(
                {
                    "thought": thought,
                    "action": action,
                    "action_input": action_input,
                    "result": result,
                }
            )
            task.iteration = iteration

            # ---- Completion check ------------------------------------------
            if result.startswith("TASK_DONE::"):
                task.status = TaskStatus.DONE
                task.result = result.removeprefix("TASK_DONE::")
                await session.commit()
                log.info("task_complete", task_id=task.id)
                return

            await asyncio.sleep(sleep_sec)

        except Exception as exc:
            log.error("iteration_error", task_id=task.id, error=str(exc), exc_info=True)
            task.error = str(exc)
            try:
                await session.commit()
            except Exception:
                pass
            await asyncio.sleep(30)

    # ---- Max iterations reached -------------------------------------------
    task.status = TaskStatus.TIMEOUT
    task.result = "Reached maximum iterations without completing."
    await session.commit()
    log.warning("max_iterations_reached", task_id=task.id)
