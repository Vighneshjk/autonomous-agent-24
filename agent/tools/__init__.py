"""
Tool registry — single import point for all agent tools.
TOOL_REGISTRY maps tool names → {fn, description} used by the ReAct loop.
"""
from agent.tools.web_search import web_search
from agent.tools.web_scraper import scrape_url
from agent.tools.code_executor import execute_python
from agent.tools.file_manager import write_file, read_file, list_files
from agent.tools.note_taker import save_note

TOOL_REGISTRY: dict[str, dict] = {
    "web_search": {
        "fn": web_search,
        "description": "Search the web. Input: search query string.",
    },
    "scrape_url": {
        "fn": scrape_url,
        "description": "Read full content of a URL. Input: URL string.",
    },
    "execute_python": {
        "fn": execute_python,
        "description": "Run Python code. Input: valid Python code string.",
    },
    "write_file": {
        "fn": lambda inp: write_file(inp["filename"], inp["content"]),
        "description": 'Save content to a file. Input JSON: {"filename":"x.txt","content":"..."}',
    },
    "read_file": {
        "fn": read_file,
        "description": "Read a file from workspace. Input: filename string.",
    },
    "list_files": {
        "fn": lambda _: list_files(),
        "description": "List all files in workspace. Input: empty string.",
    },
    "save_note": {
        "fn": save_note,
        "description": "Save a finding or note to notes.md. Input: note text.",
    },
    "task_done": {
        "fn": lambda result: f"TASK_DONE::{result}",
        "description": (
            "Call this when the task is fully complete. "
            "Input: final result summary string."
        ),
    },
}

TOOL_LIST_TEXT: str = "\n".join(
    f"- {name}: {meta['description']}"
    for name, meta in TOOL_REGISTRY.items()
)
