"""
Note-taker tool — appends a note to workspace/notes.md.
"""
from agent.tools.file_manager import read_file, write_file


def save_note(note: str) -> str:
    """Append a note to workspace/notes.md."""
    existing = ""
    try:
        existing = read_file("notes.md")
    except Exception:
        pass
    updated = existing + f"\n\n---\n{note}"
    write_file("notes.md", updated)
    return "Note saved."
