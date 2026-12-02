"""Titles, descriptions and hashtags for clips, generated locally.

Offline method (always available, no model, no internet):
  * keywords  - 1-3 word phrases scored by how characteristic they are of
                this clip compared with the whole video (a TF-IDF-like
                ratio), with bonuses for names and numbers
  * titles    - the clip's own sentences ranked by hook strength (question,
                strong phrase, number, "you", keywords) and length, cleaned
                up (leading "So,", "And", "Well," removed); top 3 offered
  * description - the hook sentence plus the clip's key takeaway sentence
  * hashtags  - top keywords as #CamelCase (max 5)

Everything is extracted from what is actually said in the clip; nothing is
invented. The optional local language model (Phase 5b) can rewrite these
more creatively; see llm.py.
"""

import math
import re
from collections import Counter
from typing import Any, Dict, List

from app.services.ai.clip_detection.service import _contains_any
from app.services.ai.clip_detection.v2 import HOOK_PHRASES, ENDING_PHRASES

STOPWORDS = set("""
a about above after again against all also am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each
few for from further get got had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers
herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself just let's like
me more most mustn't my myself no nor not now of off on once only or other ought our ours ourselves out over
own really right same say says said see shan't she she'd she'll she's should shouldn't so some such than that
that's the their theirs them themselves then there there's these they they'd they'll they're they've thing things
think this those through to too under until up very was wasn't we we'd we'll we're we've were weren't what
what's when when's where where's which while who who's whom why why's will with won't would wouldn't you you'd
you'll you're you've your yours yourself yourselves yeah okay oh um uh well going gonna know mean actually
kind sort lot lots way even still much many one two make made want need take come go goes went good great
us sure care important every almost today yesterday tomorrow last next back big little new old first second
third time times day days year years people person someone everyone anything something nothing everything part
start end long longer able always never often keep keeping help try trying use used look looks feel feels give
put tell tells ask asked call called talk talking work works stuff guys bit happen happens happened better best
super away changed change changes enough quite pretty certainly definitely probably maybe whole kinda
""".split())
LEADING_FILLERS = re.compile(r"^(?:(?:so|and|but|well|now|okay|ok|yeah|um|uh|also|then|because|like)[,.]?\s+)+", re.IGNORECASE)
TITLE_MAX = 70
DESCRIPTION_MAX = 220


def _tokens(text: str) -> List[str]:
    """Words, plus punctuation marks as separate tokens (phrases never cross them)."""
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*|[.,!?;:]", text)


def _phrases(tokens: List[str]) -> List[str]:
    """1-3 word phrases made of non-stopwords (lowercased)."""
    out, run = [], []
    for t in tokens + ["."]:
        low = t.lower()
        if low in STOPWORDS or low in {".", ",", "!", "?", ";", ":"} or len(low) < 2:
            for n in (1, 2, 3):
                for i in range(len(run) - n + 1):
                    out.append(" ".join(run[i:i + n]))
            run = []
        else:
            run.append(low)
    return out


def keywords(clip_text: str, video_text: str, top: int = 8) -> List[str]:
    clip_tokens = _tokens(clip_text)
    clip_counts = Counter(_phrases(clip_tokens))
    video_counts = Counter(_phrases(_tokens(video_text)))
    # words written with a capital inside a sentence are likely names
    proper = {t.lower() for i, t in enumerate(clip_tokens)
              if i > 0 and t[0].isupper() and t.lower() not in STOPWORDS and clip_tokens[i - 1] not in {".", "?", "!"}}
    scored = []
    for p, c in clip_counts.items():
        words = p.split()
        if all(len(w) < 3 for w in words) or p.isdigit():
            continue
        is_special = any(w in proper for w in words) or any(ch.isdigit() for ch in p)
        # single words: only if repeated, a name or a number; 3-word phrases only if repeated
        if len(words) == 1 and c < 2 and not is_special:
            continue
        if len(words) == 3 and c < 2:
            continue
        if len(words) == 1 and words[0].endswith("ly"):
            continue
        specificity = c / max(1, video_counts.get(p, c))          # 1.0 = only said in this clip
        score = c * (0.5 + specificity) * (1 + 0.6 * (len(words) - 1))
        score *= 1.8 if any(w in proper for w in words) else 1.0
        score *= 1.3 if any(ch.isdigit() for ch in p) else 1.0
        score += math.log(1 + len(p)) * 0.1
        scored.append((score, p))
    scored.sort(reverse=True)
    picked: List[str] = []
    for _s, p in scored:
        # skip phrases contained in an already picked one (and vice versa)
        if any(p in q or q in p for q in picked):
            continue
        picked.append(p)
        if len(picked) >= top:
            break
    return picked


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if len(p.split()) >= 3]


def clean_title(sentence: str) -> str:
    s = LEADING_FILLERS.sub("", sentence.strip())
    s = s.rstrip(".").strip()
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    if len(s) > TITLE_MAX:
        cut = s[:TITLE_MAX].rsplit(" ", 1)[0].rstrip(",;:-")
        s = cut + "…"
    return s


def _hook_score(sentence: str, kws: List[str]) -> float:
    low = sentence.lower()
    score = 0.0
    if sentence.rstrip().endswith("?"):
        score += 3
    if _contains_any(sentence, HOOK_PHRASES):
        score += 3
    if re.search(r"\b\d+\b", sentence):
        score += 2
    if _contains_any(sentence, ["you", "your"]):
        score += 1
    score += sum(1 for k in kws[:5] if k in low)
    n = len(sentence.split())
    score += 2 if 5 <= n <= 14 else (0.5 if n <= 22 else -1)
    if re.match(r"^\W*(it|this|that|these|those|they|he|she)\b", low):
        score -= 1.5     # depends on earlier context
    return score


def hashtag(phrase: str) -> str:
    phrase = re.sub(r"'s\b", "", phrase)          # "earth's surface" -> "earth surface"
    tag = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", phrase))
    return "#" + tag if 3 <= len(tag) <= 24 and not tag.isdigit() else ""


def generate_offline(clip_text: str, video_text: str) -> Dict[str, Any]:
    kws = keywords(clip_text, video_text)
    sentences = _sentences(clip_text) or [clip_text.strip()]
    ranked = sorted(sentences, key=lambda s: _hook_score(s, kws), reverse=True)

    titles: List[str] = []
    for s in ranked:
        t = clean_title(s)
        if t and t.lower() not in (x.lower() for x in titles):
            titles.append(t)
        if len(titles) == 3:
            break

    hook = ranked[0] if ranked else ""
    takeaway_candidates = [s for s in sentences if s != hook]
    takeaway = ""
    if takeaway_candidates:
        takeaway = max(
            takeaway_candidates,
            key=lambda s: (3 if _contains_any(s, ENDING_PHRASES) else 0) + sum(1 for k in kws[:5] if k in s.lower()),
        )
    def tidy(sentence: str) -> str:
        t = LEADING_FILLERS.sub("", sentence).strip()
        return t[:1].upper() + t[1:] if t else t

    desc = tidy(hook)
    if takeaway and len(desc) + len(takeaway) + 1 <= DESCRIPTION_MAX:
        desc = f"{desc} {tidy(takeaway)}"
    if len(desc) > DESCRIPTION_MAX:
        desc = desc[:DESCRIPTION_MAX].rsplit(" ", 1)[0] + "…"
    desc = desc[:1].upper() + desc[1:] if desc else desc

    tags: List[str] = []
    for k in kws:
        h = hashtag(k)
        if h and h.lower() not in (t.lower() for t in tags):
            tags.append(h)
        if len(tags) == 5:
            break

    return {"titles": titles, "description": desc, "hashtags": tags, "keywords": kws[:8], "method": "offline"}
