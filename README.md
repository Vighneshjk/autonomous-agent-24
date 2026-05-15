# Autonomous Agent 24

> A 24/7 AI agent that works on your task autonomously for up to 24 hours.  
> Powered by **Groq** (free, ultra-fast Llama 3.3 70B) + **Python** + **Docker**.

---

## Architecture

```
Browser ──► FastAPI (api/main.py)
                │
                ├─► PostgreSQL + pgvector  (tasks, logs, memories)
                ├─► Redis pub/sub          (live WebSocket stream)
                └─► Agent Loop (agent/core.py)
                        │
                        ├─► Groq LLM   (Llama 3.3 70B) ← reasoning
                        ├─► Memory     (pgvector cosine similarity)
                        └─► Tools
                              ├─ web_search     (DuckDuckGo)
                              ├─ scrape_url     (BeautifulSoup)
                              ├─ execute_python (subprocess)
                              ├─ write_file / read_file / list_files
                              ├─ save_note
                              └─ task_done
```

---

## Quickstart (under 5 minutes)

```bash
# 1. Clone / copy this project
cd autonomous-agent-24

# 2. Create your .env from the template
cp .env.example .env

# 3. Add your FREE Groq key  →  https://console.groq.com
#    Edit .env and set GROQ_API_KEY=gsk_...

# 4. Build & start everything
docker-compose up --build

# 5. Open the UI
#    http://localhost:8000/static/index.html
```

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/task` | Submit a new task `{"goal": "..."}` |
| `GET`  | `/task/{id}` | Poll status, iteration count, result |
| `GET`  | `/task/{id}/logs` | Full action log |
| `GET`  | `/tasks` | List recent tasks |
| `DELETE` | `/task/{id}` | Cancel a running task |
| `WS`   | `/ws/{id}` | Live iteration stream |
| `GET`  | `/health` | Liveness check |
| `GET`  | `/metrics` | Prometheus metrics |

### Create a task (curl)

```bash
curl -X POST http://localhost:8000/task \
  -H "Content-Type: application/json" \
  -d '{"goal": "Research the top 5 AI startups in 2025 and write a detailed report"}'
```

### Poll status

```bash
curl http://localhost:8000/task/<task_id>
```

### Stream live updates

```bash
# Install wscat:  npm i -g wscat
wscat -c ws://localhost:8000/ws/<task_id>
```

---

## Example Tasks

- _"Research the top 10 electric car companies and write a detailed comparison report"_
- _"Write a Python web scraper for news.ycombinator.com and save the top 30 stories"_
- _"Find and summarize the 5 most cited AI papers from 2024"_
- _"Write a complete business plan for a SaaS product that helps freelancers manage invoices"_
- _"Research Python async best practices and write a comprehensive guide with code examples"_

---

## Configuration (`.env`)

| Variable | Default | Description |
|----------|---------|-------------|
| `GROQ_API_KEY` | _(required)_ | Free key from console.groq.com |
| `POSTGRES_URL` | `postgresql+asyncpg://agent:secret@postgres:5432/agentdb` | DB connection string |
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection string |
| `MAX_HOURS` | `24` | Hours before deadline timeout |
| `MAX_ITERATIONS` | `500` | Hard cap on ReAct iterations |
| `AGENT_SLEEP_SECONDS` | `15` | Pause between iterations |
| `LOG_LEVEL` | `INFO` | structlog level |

---

## Project Structure

```
autonomous-agent-24/
├── agent/
│   ├── __init__.py
│   ├── core.py          # ReAct loop (the brain)
│   ├── memory.py        # pgvector semantic memory
│   ├── models.py        # SQLAlchemy ORM models
│   └── tools/
│       ├── __init__.py  # Tool registry + TOOL_LIST_TEXT
│       ├── web_search.py
│       ├── web_scraper.py
│       ├── code_executor.py
│       ├── file_manager.py
│       └── note_taker.py
├── api/
│   ├── __init__.py
│   ├── main.py          # FastAPI server
│   └── static/
│       └── index.html   # Single-page UI
├── data/
│   ├── workspace/       # Agent file output (Docker volume)
│   └── logs/
├── .env.example
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

---

## How It Works

1. **User submits a goal** via the web UI or REST API.
2. A `Task` record is created in PostgreSQL and the agent loop starts as a **FastAPI background task**.
3. Each **iteration** of the ReAct loop:
   - Recalls the top-5 semantically similar memories (pgvector).
   - Builds a prompt with goal + memories + last 10 actions.
   - Calls **Groq Llama 3.3 70B** to get `Thought / Action / Action Input`.
   - Executes the chosen tool.
   - Saves the result to the `action_logs` table.
   - Saves a memory embedding to the `memories` table.
   - Publishes a live update to Redis → WebSocket → browser.
4. Loop ends when the agent calls `task_done`, the 24-hour deadline is hit, or the user cancels.

---

## License

MIT
