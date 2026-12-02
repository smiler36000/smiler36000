"""Phase 6 render tests: logo overlay, intro/outro joins, A/V sync, 720p / 60 fps.

Uses only assets generated here with FFmpeg/OpenCV (no downloads), written
to ClipPilotData/temp on D: and removed afterwards. Takes about a minute.
"""

import os
import re
import shutil
import subprocess
import sys
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.config import FFMPEG_EXE, TEMP_DIR  # noqa: E402
from app.services.video.service import output_fps, output_size, probe_video, render_clip  # noqa: E402

FLASH_AT = 4.0          # source seconds: white frame + 1 kHz beep for 0.2 s
CLIP_START, CLIP_END = 2.0, 8.0


def ff(*args):
    subprocess.run([str(FFMPEG_EXE), "-v", "error", "-y", *args], check=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def flash_time(path):
    """First time (s) a frame is mostly white."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            return None
        if frame[frame.shape[0] // 3: 2 * frame.shape[0] // 3].mean() > 200:
            cap.release()
            return i / fps
        i += 1


def beep_time(path, after=0.0):
    """First time (s) after `after` where the audio is louder than -30 dBFS (10 ms windows)."""
    raw = subprocess.run([str(FFMPEG_EXE), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "48000",
                          "-af", "highpass=f=800", "-f", "f32le", "-"],
                         capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    a = np.frombuffer(raw, np.float32)
    w = 480
    for i in range(int(after * 48000) // w * w, len(a) - w, w):
        if np.sqrt(np.mean(a[i:i + w] ** 2)) > 10 ** (-30 / 20):
            return i / 48000
    return None


class BrandRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = str(TEMP_DIR / f"brandtest_{uuid.uuid4().hex[:6]}")
        os.makedirs(cls.dir)
        d = cls.dir
        cls.src60 = os.path.join(d, "src60.mp4")
        ff("-f", "lavfi", "-i", "color=c=0x202020:s=1280x720:r=60:d=10",
           "-f", "lavfi", "-i", "sine=f=1000:d=10:sample_rate=48000",
           "-filter_complex",
           f"[0:v]drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='between(t,{FLASH_AT},{FLASH_AT + 0.2})'[v];"
           f"[1:a]volume=0:enable='not(between(t,{FLASH_AT},{FLASH_AT + 0.2}))'[a]",
           "-map", "[v]", "-map", "[a]", "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac", cls.src60)
        cls.src30 = os.path.join(d, "src30.mp4")
        ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6", "-c:v", "mpeg4", cls.src30)
        cls.intro = os.path.join(d, "intro.mp4")      # 3 s, with a 440 Hz tone
        ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
           "-c:v", "mpeg4", "-c:a", "aac", "-shortest", cls.intro)
        cls.outro = os.path.join(d, "outro.mp4")      # 2 s, 4:3, no audio
        ff("-f", "lavfi", "-i", "color=c=blue:s=640x480:r=24:d=2", "-c:v", "mpeg4", cls.outro)
        cls.logo = os.path.join(d, "logo.png")        # opaque red disc on transparent background
        img = np.zeros((200, 400, 4), np.uint8)
        cv2.ellipse(img, (200, 100), (190, 90), 0, 0, 360, (0, 0, 255, 255), -1)
        cv2.imwrite(cls.logo, img)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def out(self, name):
        return os.path.join(self.dir, name)

    def test_sizes_and_fps_rules(self):
        self.assertEqual(output_size("9:16", "720"), (720, 1280))
        self.assertEqual(output_size("16:9", "720"), (1280, 720))
        self.assertEqual(output_size("1:1", "1080"), (1080, 1080))
        self.assertEqual(output_fps(60, 59.94), 60)
        self.assertEqual(output_fps(60, 30.0), 30)      # never invents frames
        self.assertEqual(output_fps(30, 60.0), 30)

    def test_logo_overlay_corner_and_opacity(self):
        logo = {"path": self.logo, "position": "top-right", "size": 20, "opacity": 1.0, "margin": 4}
        out = render_clip(self.src30, 0, 3, self.out("logo.mp4"), aspect="9:16", resolution="720",
                          brand={"logo": logo})
        info = probe_video(out)
        self.assertEqual((info["width"], info["height"]), (720, 1280))
        cap = cv2.VideoCapture(out)
        cap.set(cv2.CAP_PROP_POS_FRAMES, 30)
        _ok, f = cap.read()
        # logo is 144 px wide at x = 720-28-144 .. 720-28, y = 28 .. 100
        b, g, r = f[64, 720 - 28 - 72].astype(int)
        self.assertGreater(r, 180)
        self.assertLess(g, 90)
        # opposite corner untouched
        b2, g2, r2 = f[64, 100].astype(int)
        self.assertFalse(r2 > 180 and g2 < 90)
        # half opacity: noticeably less red over the same pixel
        logo_half = {**logo, "opacity": 0.5, "position": "bottom-left"}
        out2 = render_clip(self.src30, 0, 3, self.out("logo_half.mp4"), aspect="9:16", resolution="720",
                           brand={"logo": logo_half})
        cap = cv2.VideoCapture(out2)
        cap.set(cv2.CAP_PROP_POS_FRAMES, 30)
        _ok, f2 = cap.read()
        b3, g3, r3 = f2[1280 - 64, 28 + 72].astype(int)
        self.assertGreater(r3 - g3, 40)          # tinted red ...
        self.assertGreater(g3, 25)               # ... but the video shows through

    def test_intro_outro_duration_and_sync(self):
        brand = {"intro": {"path": self.intro, "duration": 3.0, "has_audio": True},
                 "outro": {"path": self.outro, "duration": 2.0, "has_audio": False}}
        out = render_clip(self.src60, CLIP_START, CLIP_END, self.out("bumpers.mp4"), aspect="16:9",
                          resolution="720", fps_out=60, brand=brand)
        info = probe_video(out)
        self.assertAlmostEqual(info["duration"], 3 + 6 + 2, delta=0.15)
        self.assertAlmostEqual(info["fps"], 60, delta=0.5)
        self.assertTrue(info["has_audio"])
        expected = 3.0 + (FLASH_AT - CLIP_START)
        ft, bt = flash_time(out), beep_time(out, after=3.2)
        self.assertAlmostEqual(ft, expected, delta=0.05)
        self.assertAlmostEqual(bt, expected, delta=0.05)
        self.assertLess(abs(ft - bt), 0.04)      # lip-sync within ~1 frame at 30 fps

    def test_cuts_plus_bumpers_stay_in_sync(self):
        brand = {"intro": {"path": self.intro, "duration": 3.0, "has_audio": True}}
        segs = [(0.0, 1.0), (1.5, 6.0)]           # 0.5 s removed before the flash
        out = render_clip(self.src60, CLIP_START, CLIP_END, self.out("cuts.mp4"), aspect="9:16",
                          resolution="720", segments=segs, normalize_audio=True, brand=brand)
        info = probe_video(out)
        self.assertAlmostEqual(info["duration"], 3 + 5.5, delta=0.15)
        expected = 3.0 + (FLASH_AT - CLIP_START) - 0.5
        ft, bt = flash_time(out), beep_time(out, after=3.2)
        self.assertAlmostEqual(ft, expected, delta=0.06)
        self.assertAlmostEqual(bt, expected, delta=0.06)

    def test_plain_60fps_source_at_30fps_in_sync(self):
        segs = [(0.0, 1.0), (1.5, 6.0)]
        out = render_clip(self.src60, CLIP_START, CLIP_END, self.out("plain.mp4"), aspect="9:16",
                          resolution="720", segments=segs, normalize_audio=True)
        expected = (FLASH_AT - CLIP_START) - 0.5
        ft, bt = flash_time(out), beep_time(out)
        self.assertAlmostEqual(bt, expected, delta=0.03)
        self.assertAlmostEqual(ft, expected, delta=0.04)

    def test_silent_clip_with_silent_outro(self):
        brand = {"outro": {"path": self.outro, "duration": 2.0, "has_audio": False}}
        out = render_clip(self.src30, 0, 4, self.out("silent.mp4"), aspect="1:1", resolution="720", brand=brand)
        info = probe_video(out)
        self.assertAlmostEqual(info["duration"], 6.0, delta=0.15)
        self.assertEqual((info["width"], info["height"]), (720, 720))


if __name__ == "__main__":
    unittest.main()
