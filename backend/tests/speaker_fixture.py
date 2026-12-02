"""Build a two-voice dialogue WAV with known speaker turns, using the
Windows built-in voices (Microsoft David / Zira via System.Speech).
Nothing is downloaded. Used by test_speakers.py and the Phase 7 benchmark."""

import os
import subprocess
import wave
from typing import List, Optional, Tuple

import numpy as np

LINES = [
    (0, "Welcome back to the show. Today we are talking about how people learn new skills quickly."),
    (1, "Thanks for having me. The short answer is that most people practise the wrong things."),
    (0, "What do you mean by the wrong things?"),
    (1, "They repeat what already feels comfortable, instead of working at the edge of their ability."),
    (0, "So how should a beginner spend their first week?"),
    (1, "Pick one small skill, practise it for ten focused minutes a day, and get feedback quickly."),
    (0, "That sounds simple. Why do so few people do it?"),
    (1, "Because it feels uncomfortable. Real progress usually does, at least at the start."),
    (0, "Great advice. Thank you so much for joining us today."),
]
VOICES = ("Microsoft David Desktop", "Microsoft Zira Desktop")
GAP = 0.6


def voices_available() -> bool:
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer)"
             ".GetInstalledVoices() | % { $_.VoiceInfo.Name }"],
            capture_output=True, text=True, timeout=60).stdout
        return all(v in out for v in VOICES)
    except Exception:
        return False


def _speak(text: str, voice: str, path: str) -> None:
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.SelectVoice('{voice}');"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono);"
        f"$s.SetOutputToWaveFile('{path}', $f);"
        f"$s.Speak('{text.replace(chr(39), chr(39) * 2)}');"
        "$s.Dispose()"
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, timeout=120,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _read(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def _trim(a: np.ndarray) -> np.ndarray:
    """Remove the synthesiser's leading/trailing silence so the turn times are exact."""
    idx = np.nonzero(np.abs(a) > 300)[0]
    return a[idx[0]: idx[-1] + 1] if len(idx) else a


def build(out_wav: str, work_dir: str, lines=LINES) -> List[Tuple[float, float, int]]:
    """Writes the dialogue (16 kHz mono 16-bit). Returns ground truth [(start, end, speaker)]."""
    parts, truth, t = [], [], 0.0
    gap = np.zeros(int(GAP * 16000), np.int16)
    for i, (spk, text) in enumerate(lines):
        p = os.path.join(work_dir, f"line{i}.wav")
        _speak(text, VOICES[spk], p)
        a = _trim(_read(p))
        os.remove(p)
        truth.append((round(t, 3), round(t + len(a) / 16000, 3), spk))
        parts += [a, gap]
        t += len(a) / 16000 + GAP
    audio = np.concatenate(parts)
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(audio.tobytes())
    return truth


def accuracy(truth, segments, step: float = 0.05) -> dict:
    """{"attribution": share of detected speech (inside true turns) given to the right
    speaker (best label mapping), "coverage": share of true turn time that was detected}."""
    from itertools import permutations

    if not segments:
        return {"attribution": 0.0, "coverage": 0.0}
    found = sorted({s["speaker"] for s in segments})
    real = sorted({s for _a, _b, s in truth})
    best = {"attribution": 0.0, "coverage": 0.0}
    for perm in permutations(found, min(len(found), len(real))):
        mapping = dict(zip(perm, real))
        ok = labelled = total = 0
        for a, b, spk in truth:
            t = a
            while t < b:
                total += 1
                for s in segments:
                    if s["start"] <= t < s["end"]:
                        labelled += 1
                        ok += mapping.get(s["speaker"]) == spk
                        break
                t += step
        att = ok / labelled if labelled else 0.0
        if att > best["attribution"]:
            best = {"attribution": round(att, 3), "coverage": round(labelled / total, 3) if total else 0.0}
    return best
