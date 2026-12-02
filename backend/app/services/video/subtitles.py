"""Build burn-in captions (ASS format) from Whisper word timestamps.

Captions are short phrases (a few words at a time), which is the usual
style for short-form video. Times are shifted so the clip starts at 0.
"""

from typing import List, Dict, Any, Optional

MAX_WORDS = 4          # words per caption line
MAX_CAPTION_SECONDS = 2.5
GAP_BREAK_SECONDS = 0.6  # a pause this long starts a new caption


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _chunks_from_words(words: List[Dict[str, Any]], start: float, end: float):
    inside = [w for w in words if w.get("end", 0) > start and w.get("start", 0) < end and w.get("word", "").strip()]
    chunk: List[Dict[str, Any]] = []
    for w in inside:
        if chunk and (
            len(chunk) >= MAX_WORDS
            or w["start"] - chunk[-1]["end"] > GAP_BREAK_SECONDS
            or w["end"] - chunk[0]["start"] > MAX_CAPTION_SECONDS
            or chunk[-1]["word"].strip().endswith((".", "?", "!"))
        ):
            yield chunk
            chunk = []
        chunk.append(w)
    if chunk:
        yield chunk


def build_ass(
    start: float,
    end: float,
    width: int,
    height: int,
    words: Optional[List[Dict[str, Any]]] = None,
    segments: Optional[List[Dict[str, Any]]] = None,
) -> Optional[str]:
    """Return ASS file contents for [start, end], or None if there is no speech."""
    font_size = int(min(width, height) * (0.075 if height > width else 0.06))
    margin_v = int(height * (0.22 if height > width else 0.08))
    outline = max(2, font_size // 14)

    events = []
    if words:
        for chunk in _chunks_from_words(words, start, end):
            a = max(chunk[0]["start"], start) - start
            b = min(chunk[-1]["end"], end) - start
            text = _escape(" ".join(w["word"].strip() for w in chunk))
            if text and b > a:
                events.append((a, b, text))
    elif segments:  # fallback: whole segments
        for s in segments:
            if s.get("end", 0) > start and s.get("start", 0) < end:
                a = max(s["start"], start) - start
                b = min(s["end"], end) - start
                text = _escape(s.get("text", ""))
                if text and b > a:
                    events.append((a, b, text))
    if not events:
        return None

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial,{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1,2,{int(width*0.06)},{int(width*0.06)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [
        f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Caption,,0,0,0,,{text}"
        for a, b, text in events
    ]
    return header + "\n".join(lines) + "\n"
