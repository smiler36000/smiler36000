"""Clip detection v2: sentence-based windows + text, audio and delivery signals.

Why v2: v1 built windows from Whisper *segments*, which sometimes start or
end mid-sentence. v2 rebuilds sentences from word timestamps, so every clip
starts at the beginning of a sentence and ends at the end of one.

Score (0-100), all computed locally and explained in `reasons`:
  content    up to 30  keyword signals from v1 (questions, surprise, story...)
  hook       up to 20  how the clip opens: question, hook phrase, number, "you"
  ending     up to 8   conclusion phrases / clean sentence end
  duration   up to 15  inside the ideal length range
  energy     up to 12  louder / more dynamic than the rest of the video
  pace       up to 8   lively speaking rate (not rushed, not dragging)
  coherence  up to 7   optional: sentences stay on one topic (local MiniLM model)
  speakers   -6..+6    optional (speaker detection): starts as a speaker begins,
                       question-and-answer exchange; penalty if it opens on an
                       answer whose question (another speaker) is cut off
  penalties  starts mid-thought ("And...", "That's why..."), dead air

Honest limits: these are heuristics tuned for spoken content. They estimate
what is likely engaging; they cannot predict how a clip will perform.
"""

import re
import statistics
from typing import Any, Callable, Dict, List, Optional

from app.services.ai.clip_detection.service import ClipDetectionService, _contains_any, _count

SENTENCE_END = (".", "?", "!")
PAUSE_SPLIT_SECONDS = 1.2     # a pause this long also ends a sentence
MAX_SENTENCE_WORDS = 45       # very long run-ons are split here
DEAD_AIR_GAP = 0.7            # silences longer than this count as dead air
MIN_RELATIVE_SCORE = 0.4      # don't suggest clips scoring under 40% of the best one

HOOK_PHRASES = [
    "here's the thing", "here's why", "the secret", "the truth is", "nobody tells you", "you need to",
    "you won't believe", "the biggest", "the most important", "let me show you", "i'm going to show",
    "stop", "never", "most people", "what if", "did you know", "the reason", "the problem is",
]
DANGLING_STARTS = {"and", "but", "so", "because", "which", "then", "also", "or", "plus", "though", "although"}
REFERENCE_STARTS = {"it", "this", "that", "these", "those", "they", "he", "she", "there"}
ENDING_PHRASES = ["in conclusion", "to summarize", "that's why", "the lesson", "bottom line", "that's it",
                  "remember", "the key is", "so if you", "try it"]


def build_sentences(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group words into sentences using punctuation, long pauses and a length cap."""
    sentences, cur = [], []
    for w in words:
        text = (w.get("word") or "").strip()
        if not text:
            continue
        if cur and (w["start"] - cur[-1]["end"] > PAUSE_SPLIT_SECONDS or len(cur) >= MAX_SENTENCE_WORDS):
            sentences.append(cur)
            cur = []
        cur.append({"word": text, "start": float(w["start"]), "end": float(w["end"])})
        if text.endswith(SENTENCE_END):
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    return [
        {"start": s[0]["start"], "end": s[-1]["end"], "words": s, "text": " ".join(x["word"] for x in s)}
        for s in sentences
    ]


class _AudioStats:
    def __init__(self, envelope: Optional[Dict[str, Any]], words: List[Dict[str, Any]]):
        self.hop = (envelope or {}).get("hop") or 0.25
        self.db = (envelope or {}).get("db") or []
        speech = [self._at((w["start"] + w["end"]) / 2) for w in words] if self.db else []
        speech = [x for x in speech if x is not None and x > -70]
        self.ok = len(speech) >= 20
        self.median = statistics.median(speech) if self.ok else None
        self.spread = (statistics.pstdev(speech) or 1.0) if self.ok else None

    def _at(self, t: float) -> Optional[float]:
        i = int(t / self.hop)
        return self.db[i] if 0 <= i < len(self.db) else None

    def window(self, words: List[Dict[str, Any]]) -> Optional[float]:
        vals = [self._at((w["start"] + w["end"]) / 2) for w in words]
        vals = [v for v in vals if v is not None and v > -70]
        return statistics.mean(vals) if vals else None


def _first_word(text: str) -> str:
    m = re.match(r"\W*([\w']+)", text.lower())
    return m.group(1) if m else ""


def detect_v2(
    words: List[Dict[str, Any]],
    config: Dict[str, Any],
    envelope: Optional[Dict[str, Any]] = None,
    exclude: Optional[List[tuple]] = None,
    limit: Optional[int] = None,
    coherence: Optional[Callable[[List[str]], Optional[float]]] = None,
    speakers: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    v1 = ClipDetectionService(config)
    cfg = v1.config
    min_d, max_d = cfg["min_clip_duration"], cfg["max_clip_duration"]
    target, ideal_max = cfg["default_target_duration"], cfg["ideal_max_duration"]
    limit = cfg["max_clips_per_video"] if limit is None else limit
    if limit <= 0:
        return []

    sentences = build_sentences(words)
    if not sentences:
        return []
    audio = _AudioStats(envelope, [w for s in sentences for w in s["words"]])
    rates = [len(s["words"]) / max(0.5, s["end"] - s["start"]) for s in sentences if len(s["words"]) >= 4]
    median_rate = statistics.median(rates) if rates else 2.5
    # Who says each sentence (only when speaker detection found 2+ people)
    spk = None
    if speakers and len({t["speaker"] for t in speakers}) >= 2:
        from app.services.ai.speakers import speaker_at, talk_shares
        spk = [speaker_at(speakers, s["start"], s["end"]) for s in sentences]

    candidates = []
    n = len(sentences)
    for i in range(n):
        for j in range(i, n):
            start, end = sentences[i]["start"], sentences[j]["end"]
            dur = end - start
            if dur > max_d:
                break
            if dur < min_d:
                continue
            window = sentences[i:j + 1]
            ws = [w for s in window for w in s["words"]]
            text = " ".join(s["text"] for s in window)
            first, last = window[0]["text"], window[-1]["text"]
            b: Dict[str, float] = {}
            reasons: List[str] = []

            # content signals (v1 analysers), scaled to 30
            raw = (v1._analyze_text_for_questions(text) + v1._analyze_text_for_excitement(text)
                   + v1._analyze_text_for_surprise(text) + v1._analyze_text_for_storytelling(text)
                   + v1._analyze_text_for_reactions(text) + v1._analyze_text_for_emotional(text))
            # Calibrated so ordinary engaging speech scores ~10-20 of 30
            b["content"] = round(min(30.0, raw * 30 / 45), 1)

            # hook: how it opens
            hook = 0.0
            if first.rstrip().endswith("?"):
                hook += 8; reasons.append("Opens with a question")
            if _contains_any(first, HOOK_PHRASES) or _contains_any(first, ["shocking", "amazing", "incredible"]):
                hook += 8; reasons.append("Strong opening line")
            if re.search(r"\b\d+\b", first):
                hook += 3; reasons.append("Opens with a concrete number")
            if _contains_any(first, ["you", "your"]):
                hook += 3
            b["hook"] = min(20.0, hook)

            # ending
            end_s = 0.0
            if _contains_any(last, ENDING_PHRASES):
                end_s += 5; reasons.append("Ends on a takeaway")
            if last.rstrip().endswith(SENTENCE_END):
                end_s += 3
            b["ending"] = min(8.0, end_s)

            # duration
            if target <= dur <= ideal_max:
                b["duration"] = 15.0
            else:
                b["duration"] = 9.0

            # energy (relative to this video)
            if audio.ok:
                level = audio.window(ws)
                if level is not None:
                    z = (level - audio.median) / audio.spread
                    b["energy"] = round(max(0.0, min(12.0, 6 + z * 4)), 1)
                    if z > 0.6:
                        reasons.append("Livelier delivery than the rest of the video")

            # pace
            rate = len(ws) / max(1.0, dur)
            rel = rate / median_rate
            b["pace"] = round(8.0 if 0.95 <= rel <= 1.35 else 5.0 if 0.8 <= rel <= 1.6 else 2.0, 1)
            if rel >= 1.1 and b["pace"] == 8.0:
                reasons.append("Energetic speaking pace")

            # dead air
            gaps = sum(max(0.0, ws[k + 1]["start"] - ws[k]["end"]) for k in range(len(ws) - 1)
                       if ws[k + 1]["start"] - ws[k]["end"] > DEAD_AIR_GAP)
            dead = gaps / max(1.0, dur)
            if dead > 0.08:
                b["dead_air_penalty"] = -round(min(15.0, dead * 60), 1)
                reasons.append(f"Contains pauses ({round(dead * 100)}% silence)")

            # starts mid-thought?
            fw = _first_word(first)
            if fw in DANGLING_STARTS:
                b["context_penalty"] = -12.0
                reasons.append(f'Starts mid-thought ("{first.split()[0]}…")')
            elif fw in REFERENCE_STARTS and i > 0:
                b["context_penalty"] = -5.0
                reasons.append(f'May depend on earlier context ("{first.split()[0]}…")')

            # optional topic coherence
            if coherence is not None and len(window) >= 2:
                c = coherence([s["text"] for s in window])
                if c is not None:
                    b["coherence"] = round(max(0.0, min(7.0, (c - 0.15) * 20)), 1)
                    if c > 0.4:
                        reasons.append("Stays on one topic")

            # speakers (optional)
            if spk is not None:
                sp = 0.0
                if i == 0 or (spk[i] is not None and spk[i - 1] is not None and spk[i] != spk[i - 1]):
                    prev = sentences[i - 1] if i > 0 else None
                    if prev and prev["text"].rstrip().endswith("?") and sentences[i]["start"] - prev["end"] < 2.5:
                        sp -= 6; reasons.append("Opens on an answer: the question before it is cut off")
                    else:
                        sp += 3; reasons.append("Starts as a speaker begins")
                in_window = [spk[k] for k in range(i, j + 1) if spk[k] is not None]
                changes = sum(1 for a, c in zip(in_window, in_window[1:]) if a != c)
                asked = any(sentences[k]["text"].rstrip().endswith("?") and spk[k] is not None
                            and k + 1 <= j and spk[k + 1] is not None and spk[k + 1] != spk[k]
                            for k in range(i, j + 1))
                if asked:
                    sp += 3; reasons.append("Question and answer between speakers")
                b["speakers"] = max(-6.0, min(6.0, sp))
                window_speakers = len(set(in_window))
            score = round(max(0.0, min(100.0, sum(b.values()))), 1)
            if b["content"] >= 15:
                reasons.insert(0, "Rich in engaging language")
            if b["duration"] == 15.0:
                reasons.append("Ideal length")
            # Always true in v2: say so when nothing else stands out
            reasons.append("Complete sentences from start to end")
            candidates.append({
                "start_time": round(start, 2),
                "end_time": round(end, 2),
                "duration": round(dur, 2),
                "text": text,
                "title": v1._make_title(text),
                "score": score,
                "breakdown": b,
                "details": {"version": 2, "breakdown": b, "reasons": reasons[:5],
                            **({"speakers": {"count": window_speakers, "changes": changes,
                                             "shares": {str(k): v for k, v in talk_shares(speakers, start, end).items()}}}
                               if spk is not None else {})},
            })

    candidates.sort(key=lambda c: (-c["score"], abs(c["duration"] - target)))
    blocked = [{"start_time": s, "end_time": e, "duration": e - s} for s, e in (exclude or []) if e > s]
    # Clips that start mid-thought ("And...", "So...") are only used when
    # nothing else fits: better fewer, self-contained clips than filler.
    # Also skip weak filler: a clip scoring under MIN_RELATIVE_SCORE of the best
    # suggestion is left out (fewer, stronger clips).
    def pick(pool):
        for cand in pool:
            if len(selected) >= limit:
                return
            if selected and cand["score"] < MIN_RELATIVE_SCORE * selected[0]["score"]:
                return
            if all(v1._overlap_fraction(cand, s) <= cfg["max_overlap"] for s in selected + blocked):
                selected.append(cand)

    selected: List[Dict[str, Any]] = []
    pick([c for c in candidates if c["breakdown"].get("context_penalty", 0) > -12])
    if not selected:
        pick(candidates)
    return selected
