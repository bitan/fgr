"""Import path for the monorepo layout.

The API lives in `backend/` and the vision pipeline in `vision/`, as siblings.
Running `uvicorn app.main:app` from `backend/` puts only that directory on
sys.path, so `import vision` would fail. Rather than force an install step on
whoever is demoing this, the repository root is added here, once, explicitly.

In the container the same thing is achieved with PYTHONPATH=/srv (see the
Dockerfile), so this shim is a no-op there.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = REPO_ROOT / "vision"


def ensure_repo_root_on_path() -> bool:
    """Return True when the vision package is importable."""
    if VISION_DIR.exists() and str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        import vision  # noqa: F401
        return True
    except ImportError:
        return False
