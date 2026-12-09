"""Natural-language editing commands -> structured, validated actions.

This is a local, rule-based interpreter (no cloud AI, no cost).  It
recognises a fixed set of editing intents and their parameters; anything it
does not understand is reported back honestly with examples instead of being
guessed.  One message can contain several instructions ("make all clips
vertical and add karaoke captions"); they run in the order written.

Output: [{"action", "params", "targets", "pos"}] where targets is
{"kind": all|ranks|top|active|last|default, "ranks": [...], "n": int,
 "plural": bool}.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "twenty-five": 25, "twenty five": 25,
    "thirty": 30, "forty": 40, "fifty": 50, "a few": 3, "a couple of": 2, "a couple": 2, "a dozen": 12,
}
_NUM = r"(?:\d+|" + "|".join(sorted((re.escape(k) for k in NUM_WORDS), key=len, reverse=True)) + r")"


def to_int(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    s = s.strip().lower()
    if s.isdigit():
        return int(s)
    return NUM_WORDS.get(s)


CAPTION_STYLE_WORDS = [
    (r"karaoke", "karaoke"),
    (r"podcast", "podcast"),
    (r"bold highlight|highlight(?:ed)? words?|word highlight|highlighted", "highlight"),
    (r"pop(?:-| )?in|popping|\bpop\b", "pop"),
    (r"boxed|\bbox\b", "boxed"),
    (r"minimal|subtle|small and simple", "minimal"),
    (r"\bbold\b|impact", "bold"),
    (r"clean|simple|plain", "clean"),
    (r"animated|creator|professional|dynamic", "highlight"),
]
THUMB_STYLE_WORDS = [
    (r"reaction", "reaction"),
    (r"podcast|interview", "podcast"),
    (r"educational|tutorial|explainer", "educational"),
    (r"entertainment|fun|playful", "entertainment"),
    (r"clean|professional|minimal", "clean"),
    (r"bold|dramatic", "bold"),
]


def _first(patterns, text) -> Optional[str]:
    for pat, val in patterns:
        if re.search(pat, text):
            return val
    return None


# ---------------------------------------------------------------- targets

def parse_targets(t: str) -> Dict[str, Any]:
    """Which clips a sentence is about."""
    # Durations ("to 30 seconds", "by 5s") are not clip numbers.
    t = re.sub(r"\b(?:to|under|below|by|max(?:imum)?)\s*\d+\s*(?:s|sec|secs|seconds)\b", " ", t)
    t = re.sub(r"https?://\S+", " ", t)
    m = re.search(r"\b(?:top|best|first)\s+(" + _NUM + r")\b(?!\s*(?:s|sec|seconds))", t)
    if m and to_int(m.group(1)):
        return {"kind": "top", "n": to_int(m.group(1))}
    m = re.search(r"\b(?:clips?|videos?|shorts?|#)\s*((?:\d+\s*(?:,|and|&|-|to|–)\s*)*\d+)\b", t)
    if m:
        ranks: List[int] = []
        for part in re.split(r"\s*(?:,|and|&)\s*", m.group(1)):
            r = re.match(r"(\d+)\s*(?:-|to|–)\s*(\d+)", part)
            if r:
                a, b = int(r.group(1)), int(r.group(2))
                ranks += list(range(min(a, b), max(a, b) + 1))
            elif part.strip().isdigit():
                ranks.append(int(part))
        if ranks:
            return {"kind": "ranks", "ranks": ranks}
    if re.search(r"\b(all|every|each|everything)\b", t):
        return {"kind": "all"}
    if re.search(r"\b(them|those|these|the same ones)\b", t):
        return {"kind": "last"}
    if re.search(r"\b(it|this( one| clip)?|current( clip)?|selected( clip)?|that( one| clip)?)\b", t):
        return {"kind": "active"}
    plural = bool(re.search(r"\b(clips|videos|thumbnails|titles|descriptions|shorts)\b", t))
    return {"kind": "default", "plural": plural}


# ---------------------------------------------------------------- intents

def _sentences(text: str) -> List[tuple]:
    """Split into instructions, keeping each one's position."""
    out, pos = [], 0
    for part in re.split(r"(?<=[.!?;])\s+|\n+|\s+(?:and then|then|also|after that|plus)\s+", text):
        if part and part.strip():
            idx = text.find(part, pos)
            out.append((max(idx, 0), part.strip()))
            pos = max(idx, 0) + len(part)
    return out or [(0, text)]


def parse(text: str, context: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    context = context or {}
    raw = text.strip()
    t_all = raw.lower()
    found: List[Dict[str, Any]] = []

    def add(action, params=None, pos=0, scope_text=t_all):
        found.append({"action": action, "params": params or {}, "targets": parse_targets(scope_text), "pos": pos})

    # A YouTube link starts an import (always confirmed by the user first)
    m = re.search(r"(https?://\S*(?:youtube\.com|youtu\.be)\S*)", raw, re.I)
    if m:
        rest = (raw[:m.start()] + " " + raw[m.end():]).lower()
        n = re.search(r"\b(" + _NUM + r")\s+(?:\w+\s+){0,2}clips?", rest)
        add("import_video", {"url": m.group(1).rstrip(").,"), "clip_count": to_int(n.group(1)) if n else None,
                             "render": not re.search(r"don'?t render|without render|only find|just find", t_all)})
        return found

    if context.get("pending"):
        if re.match(r"^\s*(yes|yeah|yep|y|confirm(ed)?|go ahead|ok(ay)?|sure|do it|i (do )?(own|have (the )?(permission|rights))|"
                    r"i have permission|i own it|it'?s mine)\b", t_all):
            return [{"action": "confirm", "params": {}, "targets": {"kind": "default"}, "pos": 0}]
        if re.match(r"^\s*(no|nope|cancel|stop|don'?t|never mind)\b", t_all):
            return [{"action": "cancel_pending", "params": {}, "targets": {"kind": "default"}, "pos": 0}]

    for pos, s in _sentences(raw):
        t = s.lower()
        n_before = len(found)

        if re.search(r"\bundo\b|\brevert\b|take that back|go back to (the )?(previous|last) version|undo that", t):
            add("undo", {}, pos, t)
            continue
        m = re.search(r"\b(?:restore|go back to)\s+(?:version|edit|change|step)\s*#?(\d+)", t)
        if m:
            add("restore", {"n": int(m.group(1))}, pos, t)
            continue
        if re.search(r"\b(edit(ing)? history|history|what (have you|did you) (done|change)|show (me )?(the )?changes|versions)\b", t):
            add("history", {}, pos, t)
            continue
        if re.search(r"\b(help|what can you do|what commands|how do i use)\b", t):
            add("help", {}, pos, t)
            continue
        if re.search(r"\b(status|progress|how('s| is) it going|what('s| is) happening|are you (done|finished)|is it (done|ready)|"
                     r"what are you doing)\b", t):
            add("status", {}, pos, t)
            continue
        if re.search(r"what('s| is) (this|the) video about|summar(y|ise|ize) (of )?(the |this )?video|what('s| is) it about", t):
            add("about", {}, pos, t)
            continue
        m = re.match(r"^\s*(?:select|open|show( me)?|go to|work on|switch to|focus on)\s+clip\s*#?(\d+)\s*$", t)
        if m:
            add("select", {"rank": int(m.group(2))}, pos, t)
            continue

        # ---- processing mode
        if re.search(r"\b(faster|fast mode|speed over quality|prioriti[sz]e speed|quick(er)? (processing|previews?)|"
                     r"use fast processing|generate clips faster|speed it up)\b", t):
            add("set_mode", {"mode": "fast"}, pos, t)
        elif re.search(r"\b(high[- ]quality|best quality|quality over speed|maximum quality|hq mode)\b", t) \
                and not re.search(r"thumbnail", t):
            add("set_mode", {"mode": "high"}, pos, t)
        elif re.search(r"\bbalanced( mode)?\b", t):
            add("set_mode", {"mode": "balanced"}, pos, t)

        # ---- progressive priorities
        m = re.search(r"\b(?:best|top)\s+(" + _NUM + r")\s+(?:clips?\s+)?first\b|\b(" + _NUM + r")\s+best\s+(?:clips?\s+)?first\b", t)
        if m:
            n = to_int(m.group(1) or m.group(2))
            add("render_top", {"n": n, "rest": bool(re.search(r"\b(rest|remaining|others|background|afterwards|after that|later)\b", t))}, pos, t)
            continue
        if re.search(r"\b(continue|keep|carry on)\b.{0,30}\b(rest|remaining|others)\b|\b(rest|remaining)\b.{0,30}\bbackground\b", t):
            add("render_rest", {}, pos, t)
            continue

        # ---- find clips
        m = re.search(r"\b(find|generate|detect|discover|look for|search for|get( me)?|give me|create|extract|pull out|make|cut|i want|i need)\s+"
                      r"(?:me\s+)?(?:about\s+|around\s+|up to\s+|at least\s+)?(?P<n>" + _NUM + r")?\s*"
                      r"(?P<more>more|new|additional|extra|other|another)?\s*"
                      r"(?:really\s+)?(?:interesting|good|great|best|viral|short|engaging|strong|top|funny|key|important)?\s*"
                      r"(?:more\s+)?(?:moments|clips?|highlights|shorts)\b", t)
        if m and not re.search(r"\ball\s+(the\s+)?clips\b", t) and (m.group("n") or m.group(1) in (
                "find", "generate", "detect", "discover", "look for", "search for", "extract", "pull out") or m.group("more")):
            more = bool(m.group("more")) or bool(re.search(r"\b(more|additional|extra|another)\b", t))
            add("find_clips", {"count": to_int(m.group("n")), "more": more,
                               "render": not re.search(r"don'?t render|without render(ing)?|only find|just find|no render", t)}, pos, t)
            continue

        # ---- style presets (several edits at once)
        if not re.search(r"thumbnail|caption|subtitle", t):
            preset = None
            if re.search(r"(like|into|as|look like)\s+(a\s+)?(professional\s+)?podcast|podcast (style|look|clip|edit)", t):
                preset = "podcast"
            elif re.search(r"(like|as|into)\s+(a\s+)?(youtube\s+)?shorts?\b|shorts? style|\btiktok\b|\breels?\b", t):
                preset = "short"
            elif re.search(r"\b(energetic|engaging|hype|high[- ]energy|exciting|dynamic|punchy)\b", t):
                preset = "energetic"
            elif re.search(r"\b(educational|tutorial|explainer|lesson|clean (and )?professional|clean style)\b", t):
                preset = "educational"
            if preset:
                add("style_preset", {"preset": preset}, pos, t)

        # ---- aspect
        if not re.search(r"thumbnail", t):
            if re.search(r"\b(vertical|portrait|9\s*[:x/]\s*16)\b", t):
                add("set_aspect", {"aspect": "9:16"}, pos, t)
            elif re.search(r"\b(landscape|horizontal|widescreen|16\s*[:x/]\s*9)\b", t):
                add("set_aspect", {"aspect": "16:9"}, pos, t)
            elif re.search(r"\b(square|1\s*[:x/]\s*1)\b", t):
                add("set_aspect", {"aspect": "1:1"}, pos, t)

        # ---- framing
        if re.search(r"\b(follow|track)\s+(the\s+)?(face|speaker|person|subject)|keep (the )?(speaker|face|person|subject)s? "
                     r"(visible|in (the )?frame|centred|centered|in view)|don'?t cut off (the )?faces?|auto ?reframe", t):
            add("set_reframe", {"mode": "auto"}, pos, t)
        elif re.search(r"\b(cent(er|re) crop|crop (to|in) the cent(er|re)|cent(er|re) (the )?(frame|video))\b", t):
            add("set_reframe", {"mode": "center"}, pos, t)
        elif re.search(r"\b(split[- ]screen|two[- ]person|both (speakers|people) (visible|on screen)|stack(ed)? (the )?(two|both))\b", t):
            add("set_reframe", {"mode": "split"}, pos, t)
        m = re.search(r"\b(?:move|shift|pan)\s+(?:the\s+)?(?:crop|frame|framing|view)?\s*(?:a\s+(?:bit|little)\s+)?(?:more\s+)?(?:to\s+the\s+)?(left|right)\b", t)
        if m:
            add("nudge_crop", {"direction": m.group(1)}, pos, t)

        # ---- captions
        caption_ctx = re.search(r"\b(captions?|subtitles?|subs)\b", t)
        if caption_ctx and re.search(r"\b(remove|turn off|disable|without|delete|hide|no)\s+(the\s+)?(captions?|subtitles?|subs)\b", t):
            add("captions_off", {}, pos, t)
        elif caption_ctx or re.search(r"highlight (the )?(important|key) words|highlight keywords", t):
            params: Dict[str, Any] = {}
            style = _first(CAPTION_STYLE_WORDS, t)
            if style:
                params["style"] = style
            if re.search(r"\b(at the )?top\b", t):
                params["position"] = "top"
            elif re.search(r"\b(middle|cent(er|re) of the screen)\b", t):
                params["position"] = "middle"
            elif re.search(r"\bbottom\b", t):
                params["position"] = "bottom"
            if re.search(r"\b(bigger|larger|large)\b", t):
                params["size"] = "large"
            elif re.search(r"\bsmaller\b", t):
                params["size"] = "small"
            if re.search(r"\b(upper ?case|all caps|capital letters)\b", t):
                params["uppercase"] = True
            if re.search(r"highlight|keywords?|important words|key words|creator|professional", t):
                params["highlight_keywords"] = True
            if re.search(r"\b(box|background)\b", t) and "style" not in params:
                params["box_background"] = True
            if re.search(r"\b(thick|strong) outline", t):
                params["outline"] = "thick"
            elif re.search(r"\bno outline\b", t):
                params["outline"] = "none"
            add("captions", params, pos, t)

        # ---- pauses / fillers / audio / music / fades
        if re.search(r"\b(remove|cut|delete|trim|get rid of|tighten|drop)\b.{0,20}\b(silences?|pauses|dead air|gaps|awkward pauses)\b", t):
            add("remove_pauses", {"on": True}, pos, t)
        elif re.search(r"\bkeep (the )?(pauses|silences?)\b", t):
            add("remove_pauses", {"on": False}, pos, t)
        if re.search(r"\b(remove|cut|delete|get rid of)\b.{0,20}\b(fillers?|filler words|ums?|uhs?|ums and uhs)\b", t):
            add("remove_fillers", {"on": True}, pos, t)
        if re.search(r"\b(normali[sz]e|level|balance|even out|fix|boost)\b.{0,15}\b(audio|sound|volume|loudness|levels)\b|\bloudness\b", t):
            add("normalize_audio", {"on": True}, pos, t)
        if re.search(r"\b(remove|no|turn off|without|delete)\s+(the\s+)?(background\s+)?music\b", t):
            add("music", {"on": False}, pos, t)
        elif re.search(r"\b(add|put|use|include|with)\b.{0,25}\bmusic\b", t):
            vol = 0.1 if re.search(r"\b(quiet|soft|low|subtle)\b", t) else 0.18 if re.search(r"\bloud(er)?\b", t) else 0.13
            add("music", {"on": True, "volume": vol}, pos, t)
        if re.search(r"\b(remove|no|without)\s+(the\s+)?(fades?|transitions?)\b", t):
            add("fades", {"on": False}, pos, t)
        elif re.search(r"\b(fade|fades|fade in|fade out|smooth transitions?|transitions?)\b", t):
            add("fades", {"on": True}, pos, t)

        # ---- thumbnails
        thumb_ctx = bool(re.search(r"\bthumbnails?\b", t)) or (
            context.get("last_topic") == "thumbnail" and not caption_ctx)
        if thumb_ctx:
            ch: Dict[str, Any] = {}
            m = re.search(r"(?:thumbnail\s+)?(?:text|headline|title|words?)\s+(?:to|say|says|should say|:)\s*[\"“']?(?P<x>[^\"”']+?)[\"”']?\s*$", s, re.I)
            if m and re.search(r"(change|set|make|put|use|text|headline)", t):
                ch["text"] = m.group("x").strip()
            if re.search(r"\b(another|different|other|next|new|better)\s+(frame|image|picture|shot|moment)\b", t):
                ch["next_frame"] = True
            if re.search(r"\b(text|font|words|headline)\b.{0,15}\b(bigger|larger|huge|more visible)\b|\b(bigger|larger)\s+(text|font|words|headline)\b", t):
                ch["size_factor"] = 1.25
            elif re.search(r"\b(text|font|words)\b.{0,15}\bsmaller\b|\bsmaller\s+(text|font|words)\b", t):
                ch["size_factor"] = 0.8
            if re.search(r"\bdarker\b", t):
                ch["darker"] = True
            elif re.search(r"\b(brighter|lighter)\b", t):
                ch["brighter"] = True
            if re.search(r"\b(more\s+)?(attractive|eye[- ]catching|exciting|clickable|appealing|striking|catchy)\b|pop more|stand out", t):
                ch["attractive"] = True
            if re.search(r"\bmore professional\b|\bcleaner\b", t):
                ch["professional"] = True
            style = _first(THUMB_STYLE_WORDS, t) if re.search(r"\b(style|look|make|use|switch|change|as|like)\b", t) else None
            if style and not ch.get("professional"):
                ch["style"] = style
            if ch:
                add("thumbnail_revise", {"changes": ch}, pos, t)
            elif re.search(r"\b(create|make|generate|design|give me|add|need|want|produce|do)\b", t) and re.search(r"\bthumbnails?\b", t):
                add("thumbnails", {"style": _first(THUMB_STYLE_WORDS, t) or "bold"}, pos, t)

        # ---- titles / descriptions / tags
        m = re.search(r"\b(?:change|set|rename)\b.{0,25}?\btitle\b.{0,15}?\bto\s+[\"“']?(?P<x>.+?)[\"”']?\s*$", s, re.I) \
            or re.search(r"\brename\s+(?:clip\s*\d+\s+)?(?:to|as)\s+[\"“']?(?P<x>.+?)[\"”']?\s*$", s, re.I)
        if m and "thumbnail" not in t:
            add("set_title", {"title": m.group("x").strip()}, pos, t)
        elif re.search(r"\btitles?\b", t) and re.search(r"\b(new|better|different|more|other|regenerate|again|ideas|suggest|generate|write|"
                                                       r"create|give me|improve|catchier|stronger)\b", t) and "thumbnail" not in t:
            add("titles", {}, pos, t)
        if re.search(r"\bdescriptions?\b", t) and re.search(r"\b(write|generate|create|give me|make|new|redo|regenerate|add)\b", t):
            add("descriptions", {}, pos, t)
        if re.search(r"\b(hashtags?|tags|keywords|seo)\b", t) and re.search(r"\b(write|generate|create|give me|make|new|add|suggest|find)\b", t):
            add("tags", {}, pos, t)

        # ---- trimming
        if not any(f["action"] in ("remove_pauses", "remove_fillers") for f in found[n_before:]):
            m_to = re.search(r"\b(?:shorten|trim|cut(?: down)?|make)\b.{0,30}?\b(?:to|under|below|max(?:imum)?)\s*(\d+)\s*(?:s|sec|secs|seconds)\b", t)
            m_by = re.search(r"\b(?:shorten|trim|cut)\b.{0,30}?\bby\s*(\d+)\s*(?:s|sec|secs|seconds)\b", t)
            m_start = re.search(r"(\d+)\s*(?:s|sec|secs|seconds)\s+(?:off|from)\s+(?:the\s+)?(?:start|beginning|front)", t)
            m_end = re.search(r"(\d+)\s*(?:s|sec|secs|seconds)\s+(?:off|from)\s+(?:the\s+)?end", t)
            if m_start or m_end:
                add("trim", {"from_start": float(m_start.group(1)) if m_start else 0.0,
                             "from_end": float(m_end.group(1)) if m_end else 0.0}, pos, t)
            elif m_to:
                add("shorten", {"target": float(m_to.group(1))}, pos, t)
            elif m_by:
                add("shorten", {"by": float(m_by.group(1))}, pos, t)
            elif re.search(r"\b(shorten|make (it|them|this|the clips?|clip\s*\d+) shorter|shorter|tighter|trim (it|them|this|clip))\b", t):
                add("shorten", {"factor": 0.75}, pos, t)

        # ---- render / package
        if re.search(r"prepare\b.{0,25}\byoutube|youtube package|upload[- ]ready|ready (to|for) (upload|youtube)|package (it|them|clips?)", t):
            add("package", {}, pos, t)
        elif re.search(r"\b(export|render|re-?render|regenerate|redo|finish|produce)\b", t) and not re.search(
                r"\b(titles?|descriptions?|thumbnails?|hashtags?)\b", t):
            add("render", {}, pos, t)

        if len(found) > n_before and re.search(r"thumbnail", t):
            context["last_topic"] = "thumbnail"

    found.sort(key=lambda f: f["pos"])
    return found
