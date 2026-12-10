"""Burn-in captions (ASS) built from Whisper word timestamps.

Everything here is rendered by FFmpeg's libass, fully offline.

Styles (CAPTION_STYLES):
  clean      white bold text, dark outline, short phrases
  highlight  the phrase stays on screen; the word being spoken is coloured
  pop        1-2 words at a time, each one "pops" in (scale animation)
  boxed      white text on a semi-transparent dark box
  bold       big upper-case words in the accent colour, thick outline
  minimal    smaller plain text with a soft shadow

Options (CaptionOptions): style, position (bottom/middle/top), size
(small/medium/large), uppercase, keyword colouring, words per line,
text and accent colours.

Times are shifted so the clip starts at 0.
"""

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterable, List, Optional

GAP_BREAK_SECONDS = 0.6      # a pause this long starts a new caption
MAX_CAPTION_SECONDS = 2.5    # a caption never stays longer than this

CAPTION_STYLES = {
    "clean": {"label": "Clean", "words": 4},
    "highlight": {"label": "Word highlight", "words": 4},
    "pop": {"label": "Pop-in words", "words": 2},
    "boxed": {"label": "Boxed", "words": 5},
    "bold": {"label": "Bold impact", "words": 3},
    "minimal": {"label": "Minimal", "words": 6},
    "karaoke": {"label": "Karaoke fill", "words": 4},
    "podcast": {"label": "Podcast", "words": 8},
}
OUTLINES = {"auto": None, "none": 0.0, "thin": 0.5, "thick": 1.8}
POSITIONS = {"bottom": 2, "middle": 5, "top": 8}
# Windows fonts on Windows, plus free fonts everywhere (app/services/fonts.py).
# A Windows name saved earlier still works on Linux: its free stand-in is used.
from app.services import fonts as _fonts  # noqa: E402
FONTS = _fonts.caption_font_names()
_KNOWN_FONTS = set(_fonts.WINDOWS_CAPTION_FONTS) | set(_fonts.FREE_CAPTION_FONTS)
SIZES = {"small": 0.8, "medium": 1.0, "large": 1.25}

# Words that get the accent colour when keyword colouring is on
_EMPHASIS = {
    "never", "always", "secret", "truth", "best", "worst", "free", "now", "today", "why", "how",
    "incredible", "amazing", "unbelievable", "insane", "huge", "mistake", "important", "biggest",
    "fastest", "simple", "easy", "hard", "stop", "warning", "actually", "seriously", "love", "hate",
}


@dataclass
class CaptionOptions:
    style: str = "clean"
    position: str = "bottom"
    size: str = "medium"
    uppercase: bool = False
    highlight_keywords: bool = True
    words_per_line: Optional[int] = None   # None = style default
    text_color: str = "#FFFFFF"
    accent_color: str = "#FFD400"           # yellow
    # Colour each speaker's words differently (needs speaker detection);
    # speaker 1 keeps text_color, others use SPEAKER_COLORS
    speaker_colors: bool = False
    # Font family; None = the style's own font (Arial / Arial Black)
    font: Optional[str] = None
    # Semi-transparent box behind the text (any style)
    box_background: bool = False
    # Outline thickness: auto (style default) | none | thin | thick
    outline: str = "auto"

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "CaptionOptions":
        d = dict(d or {})
        o = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        if o.style not in CAPTION_STYLES:
            o.style = "clean"
        if o.position not in POSITIONS:
            o.position = "bottom"
        if o.size not in SIZES:
            o.size = "medium"
        if o.words_per_line is not None:
            o.words_per_line = max(1, min(int(o.words_per_line), 8))
        if o.font not in _KNOWN_FONTS:
            o.font = None
        if o.outline not in OUTLINES:
            o.outline = "auto"
        for attr in ("text_color", "accent_color"):
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", getattr(o, attr) or ""):
                setattr(o, attr, cls.__dataclass_fields__[attr].default)
        return o

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


SPEAKER_COLORS = ["#5CE1E6", "#FF9AD5", "#A3E36B", "#FFB25C", "#B9A6FF"]


def speaker_color(o: "CaptionOptions", speaker) -> str:
    if speaker is None or speaker == 0:
        return o.text_color
    return SPEAKER_COLORS[(int(speaker) - 1) % len(SPEAKER_COLORS)]


def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    """#RRGGBB -> &HAABBGGRR (ASS colour order is blue-green-red)."""
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _words_in_range(words: Iterable[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    out = []
    for w in words or []:
        text = (w.get("word") or "").strip()
        # Same rule as the transcript panel: a word belongs to the clip if its
        # midpoint is inside (a word cut off by the trim isn't captioned)
        if text and start <= (w.get("start", 0) + w.get("end", 0)) / 2 <= end:
            item = {"word": text, "start": max(w["start"], start), "end": min(w["end"], end)}
            if w.get("speaker") is not None:
                item["speaker"] = w["speaker"]
            out.append(item)
    return out


def chunk_words(words: List[Dict[str, Any]], max_words: int) -> List[List[Dict[str, Any]]]:
    """Split words into caption chunks: at most max_words, broken at pauses,
    sentence ends, or when a chunk would stay on screen too long."""
    chunks, chunk = [], []
    for w in words:
        if chunk and (
            len(chunk) >= max_words
            or w["start"] - chunk[-1]["end"] > GAP_BREAK_SECONDS
            or w["end"] - chunk[0]["start"] > MAX_CAPTION_SECONDS
            or chunk[-1]["word"].endswith((".", "?", "!"))
        ):
            chunks.append(chunk)
            chunk = []
        chunk.append(w)
    if chunk:
        chunks.append(chunk)
    return chunks


def _is_keyword(word: str) -> bool:
    bare = re.sub(r"[^\w%$']", "", word).lower()
    return bool(bare) and (bare in _EMPHASIS or any(ch.isdigit() for ch in bare))


def _display(word: str, o: CaptionOptions) -> str:
    return _escape(word.upper() if o.uppercase or o.style == "bold" else word)


def _styled_word(word: str, o: CaptionOptions, base: str, accent: str) -> str:
    text = _display(word, o)
    if o.highlight_keywords and _is_keyword(word):
        return "{\\c" + accent + "}" + text + "{\\c" + base + "}"
    return text


def _header(o: CaptionOptions, width: int, height: int) -> str:
    vertical = height > width
    base_size = min(width, height) * (0.075 if vertical else 0.06)
    scale = SIZES[o.size]
    style_scale = {"bold": 1.25, "pop": 1.2, "minimal": 0.8, "podcast": 0.8, "karaoke": 1.05}.get(o.style, 1.0)
    font_size = int(base_size * scale * style_scale)
    align = POSITIONS[o.position]
    margin_v = int(height * (0.22 if vertical else 0.08)) if o.position != "middle" else 0
    margin_h = int(width * 0.06)
    text = _ass_color(o.text_color)
    accent = _ass_color(o.accent_color)
    outline_c = "&H00000000"
    shadow_c = "&H80000000"
    font = "Arial"
    bold = -1
    border_style, outline, shadow = 1, max(2, font_size // 14), 1
    primary = text
    if o.style == "boxed":
        border_style, outline, shadow = 3, max(4, font_size // 6), 0
        outline_c = "&H60000000"   # box colour (semi-transparent black)
    elif o.style == "bold":
        font, outline = "Arial Black", max(3, font_size // 9)
        primary = accent
    elif o.style == "minimal":
        bold, outline, shadow = 0, max(1, font_size // 28), 1
    elif o.style == "karaoke":
        # \kf fills each word from SecondaryColour (not yet said) to PrimaryColour
        primary, accent = accent, text
        outline = max(3, font_size // 11)
    elif o.style == "podcast":
        font = "Segoe UI Semibold"
        border_style, outline, shadow = 3, max(6, font_size // 4), 0
        outline_c = "&H40101010"
    if OUTLINES.get(o.outline) is not None and border_style == 1:
        outline = int(round(max(0, font_size // 14) * OUTLINES[o.outline] + (0 if o.outline == "none" else 1)))
        if o.outline == "none":
            outline = 0
    if o.box_background and border_style != 3:
        border_style, outline, shadow = 3, max(5, font_size // 5), 0
        outline_c = "&H50000000"
    if o.font:
        font = o.font
    font = _fonts.caption_family(font)          # free stand-in where Windows fonts don't exist
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{font_size},{primary},{accent},{outline_c},{shadow_c},{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{align},{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def build_events(words: List[Dict[str, Any]], start: float, o: CaptionOptions) -> List[tuple]:
    """(start_s, end_s, ass_text) events, times relative to the clip start."""
    base = _ass_color(o.accent_color if o.style == "bold" else o.text_color)
    accent = _ass_color(o.accent_color if o.style != "bold" else o.text_color)
    max_words = o.words_per_line or CAPTION_STYLES[o.style]["words"]
    events = []
    # With speaker colours, a caption line never mixes two speakers
    runs: List[List[Dict[str, Any]]] = []
    for w in words:
        if o.speaker_colors and runs and runs[-1][-1].get("speaker") != w.get("speaker"):
            runs.append([w])
        elif runs:
            runs[-1].append(w)
        else:
            runs.append([w])
    chunks = [c for run in runs for c in chunk_words(run, max_words)]
    default_base = base
    for chunk in chunks:
        c_start, c_end = chunk[0]["start"] - start, chunk[-1]["end"] - start
        base = default_base
        if o.speaker_colors and o.style != "bold" and chunk[0].get("speaker") not in (None, 0):
            base = _ass_color(speaker_color(o, chunk[0]["speaker"]))
        speaker_tag = "{\\c" + base + "}" if base != default_base else ""
        if o.style == "highlight":
            # One event per word: whole phrase visible, current word coloured
            for i, w in enumerate(chunk):
                a = w["start"] - start
                b = (chunk[i + 1]["start"] - start) if i + 1 < len(chunk) else c_end
                parts = []
                for j, x in enumerate(chunk):
                    t = _display(x["word"], o)
                    parts.append("{\\c" + accent + "}" + t + "{\\c" + base + "}" if j == i else t)
                if b > a:
                    events.append((a, b, speaker_tag + " ".join(parts)))
        elif o.style == "karaoke":
            # Smooth left-to-right fill timed to each spoken word
            parts = []
            t = chunk[0]["start"]
            for i, w in enumerate(chunk):
                nxt = chunk[i + 1]["start"] if i + 1 < len(chunk) else chunk[-1]["end"]
                cs = max(1, int(round((max(nxt, w["end"]) - t) * 100))) if i + 1 == len(chunk) else max(1, int(round((nxt - t) * 100)))
                parts.append("{\\kf" + str(cs) + "}" + _display(w["word"], o))
                t = nxt
            events.append((c_start, c_end, speaker_tag + " ".join(parts)))
        elif o.style == "pop":
            text = " ".join(_styled_word(w["word"], o, base, accent) for w in chunk)
            pop = "{\\fscx70\\fscy70\\t(0,90,\\fscx110\\fscy110)\\t(90,160,\\fscx100\\fscy100)}"
            events.append((c_start, c_end, pop + speaker_tag + text))
        else:
            text = " ".join(_styled_word(w["word"], o, base, accent) for w in chunk)
            events.append((c_start, c_end, speaker_tag + text))
    return [(a, b, t) for a, b, t in events if b > a and t]


def build_ass(
    start: float,
    end: float,
    width: int,
    height: int,
    words: Optional[List[Dict[str, Any]]] = None,
    segments: Optional[List[Dict[str, Any]]] = None,
    options: Optional[Dict[str, Any] | CaptionOptions] = None,
) -> Optional[str]:
    """ASS file contents for [start, end], or None if nothing is said."""
    o = options if isinstance(options, CaptionOptions) else CaptionOptions.from_dict(options)
    in_range = _words_in_range(words, start, end)
    if not in_range and segments:
        # Old transcripts without word timings: spread each segment's words evenly
        for s in segments:
            if s.get("end", 0) > start and s.get("start", 0) < end:
                toks = (s.get("text") or "").split()
                if not toks:
                    continue
                step = (s["end"] - s["start"]) / len(toks)
                in_range += _words_in_range(
                    [{"word": t, "start": s["start"] + i * step, "end": s["start"] + (i + 1) * step} for i, t in enumerate(toks)],
                    start, end,
                )
    events = build_events(in_range, start, o)
    if not events:
        return None
    lines = [f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Caption,,0,0,0,,{t}" for a, b, t in events]
    return _header(o, width, height) + "\n".join(lines) + "\n"


# ------------------------------------------------------------ caption files

def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def caption_cues(words: List[Dict[str, Any]], start: float, end: float, max_words: int = 7) -> List[tuple]:
    """Plain (start, end, text) cues relative to the clip, for SRT/VTT files."""
    cues = []
    for chunk in chunk_words(_words_in_range(words, start, end), max_words):
        cues.append((chunk[0]["start"] - start, chunk[-1]["end"] - start, " ".join(w["word"] for w in chunk)))
    return cues


def to_srt(cues: List[tuple]) -> str:
    return "".join(f"{i}\n{_srt_time(a)} --> {_srt_time(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(cues, 1))


def to_vtt(cues: List[tuple]) -> str:
    return "WEBVTT\n\n" + "".join(
        f"{_srt_time(a).replace(',', '.')} --> {_srt_time(b).replace(',', '.')}\n{t}\n\n" for a, b, t in cues
    )
