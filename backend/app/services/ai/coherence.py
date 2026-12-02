"""Optional topic-coherence scoring with a small local sentence-embedding model.

Model: all-MiniLM-L6-v2 (ONNX, int8-quantised), run with onnxruntime on the
CPU; tokenizer from the `tokenizers` package (already installed with
faster-whisper). Stored in ClipPilotData/models/minilm on D:.

It is OPTIONAL: if the model files are not there, get_coherence_scorer()
returns None and clip detection simply skips the coherence signal.

Coherence of a clip = mean cosine similarity between consecutive sentences
(higher = the clip stays on one topic).
"""

import logging
import threading
from typing import Callable, List, Optional

from app.config import MODELS_DIR

logger = logging.getLogger(__name__)

MINILM_DIR = MODELS_DIR / "minilm"
MODEL_FILE = MINILM_DIR / "model_quint8_avx2.onnx"   # AVX2 build: suits the i5-6300U (no AVX-512)
TOKENIZER_FILE = MINILM_DIR / "tokenizer.json"
MAX_TOKENS = 128

_lock = threading.Lock()
_session = None
_tokenizer = None


def available() -> bool:
    return MODEL_FILE.is_file() and TOKENIZER_FILE.is_file()


def _load():
    global _session, _tokenizer
    with _lock:
        if _session is None:
            import onnxruntime as ort
            from tokenizers import Tokenizer

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            _session = ort.InferenceSession(str(MODEL_FILE), opts, providers=["CPUExecutionProvider"])
            _tokenizer = Tokenizer.from_file(str(TOKENIZER_FILE))
            _tokenizer.enable_truncation(max_length=MAX_TOKENS)
            _tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    return _session, _tokenizer


def embed(texts: List[str]):
    """Sentence embeddings (mean pooling, L2-normalised)."""
    import numpy as np

    session, tok = _load()
    enc = tok.encode_batch(texts)
    ids = np.array([e.ids for e in enc], dtype=np.int64)
    mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
    feeds = {"input_ids": ids, "attention_mask": mask}
    if any(i.name == "token_type_ids" for i in session.get_inputs()):
        feeds["token_type_ids"] = np.zeros_like(ids)
    out = session.run(None, feeds)[0]                      # (batch, tokens, 384)
    m = mask[..., None].astype(np.float32)
    vec = (out * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
    return vec / np.clip(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9, None)


def get_coherence_scorer() -> Optional[Callable[[List[str]], Optional[float]]]:
    """A function sentences -> coherence (0..1), or None if the model isn't installed.
    Embeddings are cached per sentence for the duration of one analysis."""
    if not available():
        return None
    cache: dict = {}

    def score(sentences: List[str]) -> Optional[float]:
        try:
            missing = [s for s in sentences if s not in cache]
            if missing:
                for s, v in zip(missing, embed(missing)):
                    cache[s] = v
            vecs = [cache[s] for s in sentences]
            sims = [float((a * b).sum()) for a, b in zip(vecs, vecs[1:])]
            return sum(sims) / len(sims) if sims else None
        except Exception as e:  # never let an optional signal break analysis
            logger.warning(f"Coherence scoring skipped: {e}")
            return None

    return score
