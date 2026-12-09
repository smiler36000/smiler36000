"""Creator Studio: content analysis, titles, description, tags (offline).

Everything is *extracted* from the clip's transcript (and the source video's
real title/channel/link for the credit line); nothing is invented.  Rules:

  * titles are the clip's own sentences, cleaned and shortened; long-form
    titles may add a keyword phrase that occurs in the clip ("… | Topic");
  * thumbnail text is 2-5 consecutive words that occur in the clip;
  * the description quotes/condenses the clip's sentences and adds editable
    placeholders in [square brackets] instead of made-up links or claims;
  * tags/hashtags/search phrases are keyword phrases that occur in the clip;
  * "audience" is a transparent rule from the clip's categories + topic
    words, worded as a suggestion.

The optional local language model (llm.py) can still rewrite titles in the
existing Metadata panel; this module never needs it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.services.ai.categories import categorise
from app.services.ai.metadata import (
    LEADING_FILLERS,
    STOPWORDS,
    _hook_score,
    _sentences,
    clean_title,
    hashtag,
    keywords,
)

SHORTS_TITLE_MAX = 60       # Shorts titles show ~40-60 chars on phones
LONG_TITLE_MAX = 90         # YouTube allows 100; keep room for the channel's own suffix
TAGS_CHAR_LIMIT = 480       # YouTube's tag field limit is 500 characters
THUMB_TEXT_MAX_WORDS = 5

# Channel boilerplate: never a good title, hook or thumbnail
BOILERPLATE = re.compile(
    r"\b(thanks? (you )?for watching|see you (in the )?next|(like|hit) (and|the) subscribe|"
    r"subscribe (to|for)|smash (that|the) like|welcome back|hey guys|hi everyone|hello everyone|"
    r"link (is )?in the description|don'?t forget to)\b", re.I)


# Spoken filler that keyword extraction sometimes keeps
INTERJECTIONS = {"hey", "oh", "ok", "okay", "yeah", "yes", "no", "wow", "guys", "um", "uh", "like", "right",
                 "god", "gonna", "wanna", "lol", "huh", "hmm", "well", "so", "just", "really"}


def _real_keyword(k: str) -> bool:
    return any(w not in INTERJECTIONS for w in k.lower().split())


def _content(sentences: List[str]) -> List[str]:
    kept = [s for s in sentences if not BOILERPLATE.search(s)]
    return kept or sentences

AUDIENCE = {
    "educational": "Viewers who want to learn about {topic}",
    "storytelling": "Viewers who enjoy personal stories and experiences around {topic}",
    "emotional": "Viewers drawn to heartfelt, personal moments about {topic}",
    "funny": "Viewers looking for light, funny moments about {topic}",
}


def _title_case_phrase(p: str) -> str:
    small = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "at", "by", "with"}
    words = p.split()
    return " ".join(w if (i and w in small) else (w[:1].upper() + w[1:]) for i, w in enumerate(words))


def _shorten(title: str, limit: int) -> str:
    if len(title) <= limit:
        return title
    cut = title[:limit].rsplit(" ", 1)[0].rstrip(",;:-–—")
    return cut + "…"


def _dedupe(items: List[str], limit: int) -> List[str]:
    out: List[str] = []
    for s in items:
        s = s.strip()
        if s and s.lower() not in (x.lower() for x in out):
            out.append(s)
        if len(out) >= limit:
            break
    return out


def thumbnail_texts(sentences: List[str], kws: List[str], limit: int = 4) -> List[str]:
    """Short (2-5 word) phrases that appear verbatim in the clip, best first."""
    cands = []
    for s in sentences:
        clean = LEADING_FILLERS.sub("", s).strip().rstrip(".!?,")
        words = clean.split()
        for n in (3, 4, 2, 5):
            for i in range(0, max(0, len(words) - n + 1)):
                chunk = words[i:i + n]
                if any(w[-1:] in ",;:" for w in chunk[:-1]):
                    continue          # don't run across a clause break
                low = [re.sub(r"\W", "", w.lower()) for w in chunk]
                if low[0] in STOPWORDS or low[-1] in STOPWORDS:
                    continue
                phrase = " ".join(chunk).strip(" ,;:-")
                score = sum(2 for k in kws[:6] if k in phrase.lower()) + (1 if s.rstrip().endswith("?") else 0)
                score += 1 if any(ch.isdigit() for ch in phrase) else 0
                score -= 0.3 * abs(n - 3)
                if score > 0:
                    cands.append((score, phrase))
    cands.sort(key=lambda x: -x[0])
    texts = _dedupe([p.upper() for _s, p in cands], limit)
    if not texts and kws:
        texts = [kws[0].upper()]
    return texts


def analyse(clip_text: str, video_text: str, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Content analysis + Shorts/long titles + description + tags for one clip."""
    clip_text = (clip_text or "").strip()
    source = source or {}
    kws = [k for k in keywords(clip_text, video_text or clip_text, top=14) if _real_keyword(k)][:12]
    sentences = _sentences(clip_text) or ([clip_text] if clip_text else [])
    ranked = sorted(_content(sentences), key=lambda s: _hook_score(s, kws), reverse=True)
    hook = ranked[0] if ranked else ""
    takeaway = ""
    rest = [s for s in _content(sentences) if s != hook]
    if rest:
        takeaway = max(rest, key=lambda s: sum(1 for k in kws[:6] if k in s.lower()) + (len(s.split()) <= 30))
    topic = _title_case_phrase(kws[0]) if kws else ""
    categories = categorise(clip_text)

    # ---------------------------------------------------------------- titles
    base = _dedupe([clean_title(s) for s in ranked], 8)
    shorts = _dedupe([_shorten(t.rstrip("…"), SHORTS_TITLE_MAX) for t in base], 4)
    long_titles: List[str] = []
    for t in base[:4]:
        t = t.rstrip("…")
        if topic and topic.lower() not in t.lower():
            long_titles.append(_shorten(f"{t} | {topic}", LONG_TITLE_MAX))
        long_titles.append(_shorten(t, LONG_TITLE_MAX))
    long_titles = _dedupe(long_titles, 4)

    # ---------------------------------------------------------------- tags
    hashtags = _dedupe([h for h in (hashtag(k) for k in kws) if h], 5)
    tags: List[str] = []
    total = 0
    for k in kws:
        if total + len(k) + 1 > TAGS_CHAR_LIMIT:
            break
        if k.lower() not in (t.lower() for t in tags):
            tags.append(k)
            total += len(k) + 1
    # Only phrases actually spoken in the clip (multi-word first)
    search = _dedupe([k for k in kws if len(k.split()) >= 2] + kws, 6)

    # ---------------------------------------------------------------- description
    def tidy(s: str) -> str:
        s = LEADING_FILLERS.sub("", s).strip()
        return s[:1].upper() + s[1:] if s else s

    lines = []
    if hook:
        lines.append(tidy(hook))
    summary = " ".join(tidy(s) for s in _content(sentences)[:6] if s not in (hook,))
    if summary:
        lines.append("")
        lines.append("In this clip: " + _shorten(summary, 400))
    if kws:
        lines.append("")
        lines.append("Topics: " + ", ".join(kws[:6]))
    credit = []
    if source.get("url"):
        title = source.get("title") or "the original video"
        by = f" by {source['channel']}" if source.get("channel") else ""
        lic = f" ({source['licence']})" if source.get("licence") else ""
        credit = ["", f"Clip from “{title}”{by}: {source['url']}{lic}"]
    lines += credit
    lines += ["", "[Add your links here]", "",
              "If this was useful, subscribe for more clips like this.", "", " ".join(hashtags)]
    description = "\n".join(lines).strip()

    audience = []
    for c in categories[:2]:
        audience.append(AUDIENCE[c].format(topic=kws[0] if kws else "this topic"))
    if not audience and kws:
        audience.append(f"Viewers interested in {', '.join(kws[:3])}")

    return {
        "analysis": {
            "main_topic": topic,
            "key_message": tidy(takeaway or hook),
            "best_hook": tidy(hook),
            "keywords": kws[:8],
            "categories": categories,
            "suggested_audience": audience,
            "note": "Extracted from the clip transcript with transparent rules; no external AI service.",
        },
        "titles_shorts": shorts,
        "titles_long": long_titles,
        "thumbnail_texts": thumbnail_texts(_content(sentences), kws),
        "description": description,
        "tags": tags,
        "hashtags": hashtags,
        "search_phrases": search,
    }
