"""Optional local language model for titles, descriptions and hashtags.

Not installed by default. The app works fully without it: available()
returns False and the offline generator (metadata.py) is used.

Phase 5b fills in the model runner after the user approves the download.
"""

from app.config import MODELS_DIR

LLM_DIR = MODELS_DIR / "llm"


def available() -> bool:
    return False


def queue_metadata_job(db, clip_id: int) -> dict:
    raise RuntimeError("Local AI model not installed")
