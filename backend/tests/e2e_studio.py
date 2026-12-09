"""Live Creator Studio check against the running backend (127.0.0.1:8000).

    python tests/e2e_studio.py <clip_id> [package_preset] [--no-package]

Uses an existing clip only (no downloads).  Writes outputs to
ClipPilotData (thumbnails/studio, exports/youtube) like the app does."""

import io
import json
import os
import sys
import time
import zipfile

import urllib.error
import urllib.parse
import urllib.request
import uuid


class Resp:
    def __init__(self, status, headers, content):
        self.status_code, self.headers, self.content = status, {k.lower(): v for k, v in headers.items()}, content
        self.headers = _Headers(self.headers)
        self.ok = 200 <= status < 300
        self.text = content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)


class _Headers(dict):
    def get(self, k, d=None):
        return super().get(k.lower(), d)

    def __getitem__(self, k):
        return super().__getitem__(k.lower())


class Client:
    """Minimal requests-like client on urllib (no extra packages)."""

    def _do(self, method, url, params=None, json_body=None, files=None):
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data, headers = None, {}
        if json_body is not None:
            data, headers = json.dumps(json_body).encode(), {"Content-Type": "application/json"}
        if files:
            b = uuid.uuid4().hex
            field, (name, blob, mime) = next(iter(files.items()))
            crlf = chr(13) + chr(10)
            data = (f"--{b}{crlf}Content-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"{crlf}"
                    f"Content-Type: {mime}{crlf}{crlf}").encode() + blob + f"{crlf}--{b}--{crlf}".encode()
            headers = {"Content-Type": f"multipart/form-data; boundary={b}"}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                return Resp(r.status, dict(r.headers), r.read())
        except urllib.error.HTTPError as e:
            return Resp(e.code, dict(e.headers), e.read())

    def get(self, url, params=None):
        return self._do("GET", url, params)

    def post(self, url, params=None, json=None, files=None):
        return self._do("POST", url, params, json, files)

    def put(self, url, json=None):
        return self._do("PUT", url, None, json)

API = "http://127.0.0.1:8000/api"
OUT = os.environ.get("STUDIO_E2E_OUT")   # optional folder for sample images


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        ok.failed += 1


ok.failed = 0


def main():
    clip_id = int(sys.argv[1])
    preset = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else "shorts"
    s = Client()

    o = s.get(f"{API}/studio/options").json()
    ok(len(o["thumbnail_styles"]) == 6 and o["publishing"]["available"] is False, "options: 6 styles, no publishing claimed")
    ok({"karaoke", "podcast", "clean", "bold", "minimal"} <= set(o["caption_styles"]), "options: caption styles")

    t = time.time()
    r = s.post(f"{API}/studio/clips/{clip_id}/analyse")
    ok(r.status_code == 200, f"analyse {r.status_code} in {time.time() - t:.1f}s")
    st = r.json()["studio"]
    g = st["generated"]
    print(json.dumps({k: g[k] for k in ("titles_shorts", "titles_long", "thumbnail_texts", "hashtags",
                                        "search_phrases")}, ensure_ascii=False, indent=1))
    print(json.dumps(g["analysis"], ensure_ascii=False, indent=1))
    ok(all(len(x) <= 60 for x in g["titles_shorts"]), "shorts titles <= 60 chars")

    r = s.put(f"{API}/studio/clips/{clip_id}/seo", json={"title_long": g["titles_long"][0] + " (edited)",
                                                        "tags": g["tags"] + ["my tag"], "hashtags": ["#Test", "test"]})
    sel = r.json()["studio"]["selected"]
    ok(sel["title_long"].endswith("(edited)") and "my tag" in sel["tags"] and sel["hashtags"] == ["#Test"],
       "save edited SEO")

    t = time.time()
    fr = s.get(f"{API}/studio/clips/{clip_id}/frames").json()["frames"]
    ok(len(fr) == 8 and sum(f["best"] for f in fr) == 1, f"8 candidate frames in {time.time() - t:.1f}s; "
       f"faces in {sum(1 for f in fr if f['faces'])}")
    img = s.get("http://127.0.0.1:8000" + fr[0]["url"])
    ok(img.status_code == 200 and img.headers["content-type"] == "image/jpeg", "frame image served")
    one = s.post(f"{API}/studio/clips/{clip_id}/frames", params={"t": 1.5}).json()
    ok(one.get("file", "").startswith("frame_"), "manual frame at t=1.5")

    up = io.BytesIO()
    from PIL import Image
    Image.new("RGBA", (300, 120), (255, 200, 0, 220)).save(up, "PNG")
    u = s.post(f"{API}/studio/uploads", files={"file": ("logo.png", up.getvalue(), "image/png")}).json()
    ok("id" in u, "image upload")
    bad = s.post(f"{API}/studio/uploads", files={"file": ("x.png", b"nope", "image/png")})
    ok(bad.status_code == 400, "bad upload rejected")

    for style in o["thumbnail_styles"]:
        t = time.time()
        spec = s.post(f"{API}/studio/clips/{clip_id}/thumbnail/auto", json={"style": style}).json()["spec"]
        if style == "clean":
            spec["layers"].append({"type": "image", "upload": u["id"], "x": 0.75, "y": 0.05, "w": 0.2})
            spec["layers"].append({"type": "arrow", "x1": 0.6, "y1": 0.5, "x2": 0.75, "y2": 0.3,
                                   "color": "#FF0000", "width": 16})
        p = s.post(f"{API}/studio/clips/{clip_id}/thumbnail/preview", json={"spec": spec})
        warn = json.loads(p.headers.get("X-Thumbnail-Warnings", "[]"))
        size = Image.open(io.BytesIO(p.content)).size if p.status_code == 200 else None
        ok(size == (1280, 720), f"thumbnail {style}: preview {size} in {time.time() - t:.2f}s warnings={warn}")
        if OUT:
            open(os.path.join(OUT, f"thumb_{clip_id}_{style}.jpg"), "wb").write(p.content)
    for fmt in ("jpg", "png"):
        e = s.post(f"{API}/studio/clips/{clip_id}/thumbnail/export", json={"spec": spec, "format": fmt})
        ok(e.status_code == 200 and os.path.isfile(e.headers["X-Saved-To"]) and len(e.content) < 2 * 1024 * 1024
           or fmt == "png" and e.status_code == 200,
           f"thumbnail export {fmt}: {len(e.content) // 1024} KB -> {e.headers.get('X-Saved-To')}")

    fi = s.get(f"{API}/studio/clips/{clip_id}/framing")
    ok(fi.status_code == 200, f"framing info {fi.json() if fi.ok else fi.text}")
    s.put(f"{API}/studio/clips/{clip_id}/framing", json={"reframe_x": 0.2})
    t = time.time()
    cp = s.post(f"{API}/clips/{clip_id}/caption-preview",
                json={"options": {"style": "karaoke"}, "aspect_ratio": "9:16", "seconds": 4, "reframe": "manual"})
    ok(cp.status_code == 200, f"manual-crop + karaoke preview render {time.time() - t:.1f}s {cp.text[:120]}")
    cp = s.post(f"{API}/clips/{clip_id}/caption-preview",
                json={"options": {"style": "podcast", "outline": "thick"}, "aspect_ratio": "16:9", "seconds": 3})
    ok(cp.status_code == 200, "podcast 16:9 preview render")
    for fmt in ("srt", "vtt"):
        c = s.get(f"{API}/clips/{clip_id}/captions.{fmt}")
        ok(c.status_code == 200 and "-->" in c.text, f"{fmt} download")

    if "--no-package" in sys.argv:
        print(f"\n{ok.failed} failure(s)")
        return
    t = time.time()
    pkg = s.post(f"{API}/studio/clips/{clip_id}/package",
                 json={"preset": preset, "reframe": "manual", "captions": {"style": "karaoke"}}).json()
    ok(pkg.get("status") == "pending", f"package queued #{pkg.get('id')}")
    dup = s.post(f"{API}/studio/clips/{clip_id}/package", json={"preset": preset})
    ok(dup.status_code == 409, "second package for the same clip refused while running")
    while True:
        p = s.get(f"{API}/studio/packages/{pkg['id']}").json()
        if p["status"] not in ("pending", "processing"):
            break
        time.sleep(2)
    ok(p["status"] == "completed", f"package {p['status']} in {time.time() - t:.0f}s: {p['message']}")
    print(json.dumps(p["files"], indent=1))
    need = {"video.mp4", "thumbnail.jpg", "title.txt", "description.txt", "tags.txt", "hashtags.txt",
            "captions.srt", "captions.vtt", "metadata.json", "UPLOAD_CHECKLIST.txt"}
    ok(need <= set(p["files"]), "package has every file")
    from app.services.video.service import probe_video
    pr = probe_video(os.path.join(p["folder"], "video.mp4"))
    codecs = {x["type"]: x["codec"] for x in pr["streams"]}
    want = {"shorts": (1080, 1920), "standard": (1920, 1080), "square": (1080, 1080)}[preset]
    ok((pr["width"], pr["height"]) == want and codecs.get("video") == "h264" and codecs.get("audio") == "aac",
       f"video {pr['width']}x{pr['height']} {codecs} {pr['duration']:.1f}s")
    meta = json.load(open(os.path.join(p["folder"], "metadata.json"), encoding="utf-8"))
    ok(meta["published"] is False, f"metadata says not published; title={meta['title']!r}")
    z = s.get(f"{API}/studio/packages/{pkg['id']}/zip")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist() if z.ok else []
    ok(set(names) == set(p["files"]), f"zip download {len(z.content) // 1024} KB")
    time.sleep(1)
    from app.config import TEMP_DIR
    ok(not [f for f in os.listdir(TEMP_DIR) if f.startswith("ytpkg_")], "temp zip deleted after download")
    s.put(f"{API}/studio/clips/{clip_id}/framing", json={"reframe_x": None})
    print(f"\n{ok.failed} failure(s)")


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
