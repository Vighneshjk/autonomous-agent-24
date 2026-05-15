"""
File manager tool — read/write/list files inside the agent workspace.
All paths are scoped to WORKSPACE to prevent directory traversal.
"""
import os

WORKSPACE = "/workspace"


def _safe_path(filename: str) -> str:
    """Resolve a filename to an absolute path inside WORKSPACE."""
    path = os.path.realpath(os.path.join(WORKSPACE, filename))
    if not path.startswith(os.path.realpath(WORKSPACE)):
        raise ValueError(f"Access denied: {filename}")
    return path


def write_file(filename: str, content: str) -> str:
    """Write content to a file inside the workspace."""
    path = _safe_path(filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return f"File written: {path}"


def read_file(filename: str) -> str:
    """Read and return up to 8 000 characters of a workspace file."""
    path = _safe_path(filename)
    if not os.path.exists(path):
        return f"File not found: {path}"
    with open(path, encoding="utf-8") as f:
        return f.read()[:8000]


def list_files() -> str:
    """Return a newline-separated list of all workspace files."""
    files: list[str] = []
    for root, _, fnames in os.walk(WORKSPACE):
        for fn in fnames:
            rel = os.path.join(root, fn).replace(WORKSPACE, "")
            files.append(rel)
    return "\n".join(files) if files else "No files in workspace."
