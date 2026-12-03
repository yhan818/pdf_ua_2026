"""
Handle temp files and final output writing.
"""
import os
import tempfile
from contextlib import contextmanager


@contextmanager
def temp_pdf_path(suffix=".tmp.pdf"):
    """Context manager that provides a temp path and cleans up."""
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    try:
        yield path
    finally:
        if os.path.exists(path):
            os.remove(path)


def ensure_output_dir(output_path: str):
    """Create output directory if needed."""
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)


def write_buffer_to_file(buffer, path: str):
    """Write a BytesIO buffer to disk."""
    with open(path, "wb") as f:
        f.write(buffer.getvalue())

