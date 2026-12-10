"""Fonts for thumbnails (Pillow) and burned-in captions (libass), on Windows
and Linux.

On Windows the familiar system fonts (Impact, Arial Black, Segoe UI...) are
used exactly as before. A Linux server doesn't have them and they may not be
copied there, so each one has a free stand-in (SIL Open Font License, in
backend/assets/fonts, licences alongside):

    Impact -> Anton            Arial Black -> Archivo Black
    Segoe UI -> Poppins        Bahnschrift -> Bebas Neue
    Comic Sans -> Comic Neue   Arial / Verdana / Georgia -> Liberation or
                                DejaVu if installed, else Poppins

The free fonts are also offered by name everywhere (Anton, Bebas Neue...).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

BUNDLED_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
FALLBACK_FILE = "Poppins-Bold.ttf"
IS_WINDOWS = os.name == "nt"


def _system_dirs() -> List[Path]:
    if IS_WINDOWS:
        return [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
    home = Path.home()
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".local/share/fonts", home / ".fonts"]


@lru_cache(maxsize=None)
def _system_index() -> Dict[str, str]:
    """lower-case file name -> path, for every font file on the system."""
    index: Dict[str, str] = {}
    for d in _system_dirs():
        if not d.is_dir():
            continue
        if IS_WINDOWS:
            for f in os.listdir(d):
                index.setdefault(f.lower(), str(d / f))
        else:
            for root, _dirs, files in os.walk(d):
                for f in files:
                    index.setdefault(f.lower(), os.path.join(root, f))
    return index


def find(file_name: str) -> Optional[str]:
    """A font file from the bundled folder or the system, or None."""
    bundled = BUNDLED_DIR / file_name
    if bundled.is_file():
        return str(bundled)
    return _system_index().get(file_name.lower())


# ---------------------------------------------------------------- thumbnails (Pillow: font files)
# name shown in the editor -> files to try, the original first
THUMBNAIL_FONTS: Dict[str, List[str]] = {
    "Impact": ["impact.ttf", "Anton-Regular.ttf"],
    "Arial Black": ["ariblk.ttf", "ArchivoBlack-Regular.ttf"],
    "Segoe UI Black": ["seguibl.ttf", "Poppins-Black.ttf"],
    "Segoe UI Bold": ["segoeuib.ttf", "Poppins-Bold.ttf"],
    "Bahnschrift": ["bahnschrift.ttf", "BebasNeue-Regular.ttf"],
    "Arial Bold": ["arialbd.ttf", "LiberationSans-Bold.ttf", "Poppins-Bold.ttf"],
    "Verdana Bold": ["verdanab.ttf", "DejaVuSans-Bold.ttf", "Poppins-Bold.ttf"],
    "Georgia Bold": ["georgiab.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "Poppins-Bold.ttf"],
    "Trebuchet Bold": ["trebucbd.ttf", "Poppins-Bold.ttf"],
    "Comic Sans Bold": ["comicbd.ttf", "ComicNeue-Bold.ttf"],
    # free fonts, the same on every computer
    "Anton": ["Anton-Regular.ttf"],
    "Archivo Black": ["ArchivoBlack-Regular.ttf"],
    "Bebas Neue": ["BebasNeue-Regular.ttf"],
    "Poppins Black": ["Poppins-Black.ttf"],
    "Poppins Bold": ["Poppins-Bold.ttf"],
    "Comic Neue": ["ComicNeue-Bold.ttf"],
}


def thumbnail_font_names() -> List[str]:
    """Names to offer: those whose own font is here (on Windows the classic
    ones, everywhere the free ones). Names whose original is missing still
    render (with their stand-in) for designs saved earlier."""
    return [name for name, files in THUMBNAIL_FONTS.items() if find(files[0])]


def thumbnail_font_file(name: Optional[str]) -> str:
    files = THUMBNAIL_FONTS.get(name or "") or THUMBNAIL_FONTS["Arial Black"]
    for f in files:
        path = find(f)
        if path:
            return path
    return find("arialbd.ttf") or str(BUNDLED_DIR / FALLBACK_FILE)


# ---------------------------------------------------------------- captions (libass: family names)
WINDOWS_CAPTION_FONTS = ["Arial", "Arial Black", "Segoe UI", "Segoe UI Black", "Impact", "Bahnschrift", "Verdana",
                         "Trebuchet MS", "Georgia", "Comic Sans MS", "Consolas"]
FREE_CAPTION_FONTS = ["Anton", "Archivo Black", "Bebas Neue", "Poppins", "Comic Neue"]
# Windows family -> what to ask libass for elsewhere (fontconfig substitutes
# its default font for a family that isn't installed, it never fails)
CAPTION_STAND_INS = {
    "Arial": "Liberation Sans", "Arial Black": "Archivo Black", "Segoe UI": "Poppins", "Segoe UI Black": "Poppins",
    "Segoe UI Semibold": "Poppins",
    "Impact": "Anton", "Bahnschrift": "Bebas Neue", "Verdana": "DejaVu Sans", "Trebuchet MS": "Poppins",
    "Georgia": "DejaVu Serif", "Comic Sans MS": "Comic Neue", "Consolas": "DejaVu Sans Mono",
}


def caption_font_names() -> List[str]:
    return (WINDOWS_CAPTION_FONTS if IS_WINDOWS else []) + FREE_CAPTION_FONTS


def caption_family(name: str) -> str:
    """The family to write into the .ass file on this computer."""
    if IS_WINDOWS or name in FREE_CAPTION_FONTS:
        return name
    return CAPTION_STAND_INS.get(name, name)


def fontsdir_for(work_dir: str) -> str:
    """The bundled font folder for FFmpeg's subtitles filter, written so the
    filter can read it: relative to the working folder when possible (no
    drive colon to escape on Windows), always with forward slashes."""
    target = str(BUNDLED_DIR)
    try:
        return os.path.relpath(target, work_dir).replace(os.sep, "/")
    except ValueError:            # on another drive: absolute, with the drive colon escaped
        return target.replace(os.sep, "/").replace(":", r"\:")
