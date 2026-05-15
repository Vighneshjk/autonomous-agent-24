"""
Python code execution tool — runs arbitrary Python in a subprocess.
Sandboxed via temp file; output capped to avoid memory explosion.
"""
import os
import subprocess
import tempfile


def execute_python(code: str, timeout: int = 30) -> str:
    """Write code to a temp file, execute it, and return stdout/stderr."""
    with tempfile.NamedTemporaryFile(
        suffix=".py", delete=False, mode="w", encoding="utf-8"
    ) as f:
        f.write(code)
        fname = f.name

    try:
        result = subprocess.run(
            ["python3", fname],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = result.stdout[-3000:] if result.stdout else ""
        err = result.stderr[-1000:] if result.stderr else ""
        if err:
            return f"STDOUT:\n{out}\nSTDERR:\n{err}"
        return f"OUTPUT:\n{out}"
    except subprocess.TimeoutExpired:
        return "ERROR: Code execution timed out."
    except Exception as exc:
        return f"ERROR: {exc}"
    finally:
        try:
            os.unlink(fname)
        except OSError:
            pass
