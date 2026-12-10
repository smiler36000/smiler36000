"""Phase D: the production files agree with the app, and YouTube link import
follows CLIPPILOT_URL_IMPORT in server mode."""

import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402
from app.services import url_policy as P  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def _env_example() -> dict:
    out = {}
    for line in (DEPLOY / "clippilot.env.example").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*#?\s*(CLIPPILOT_[A-Z_]+)=(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


class DeployFiles(unittest.TestCase):
    def test_every_setting_in_the_template_is_read_by_the_app(self):
        source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "backend" / "app").rglob("*.py"))
        scripts = "\n".join(p.read_text(encoding="utf-8") for p in DEPLOY.glob("*.sh"))
        for key in _env_example():
            self.assertTrue(f'"{key}"' in source or key in scripts, f"{key} isn't used anywhere")

    def test_server_mode_and_paths(self):
        env = _env_example()
        self.assertEqual(env["CLIPPILOT_AUTH"], "on")
        self.assertEqual(env["CLIPPILOT_URL_IMPORT"], "admin")
        unit = (DEPLOY / "clippilot.service").read_text(encoding="utf-8")
        self.assertTrue(env["CLIPPILOT_DB"].startswith(env["CLIPPILOT_STORAGE"]))
        self.assertIn(f"ReadWritePaths={env['CLIPPILOT_STORAGE']}", unit)       # the app can write its data, nothing else
        self.assertIn("--workers 1", unit)                                      # the job queue lives in one process
        self.assertIn("--proxy-headers", unit)
        self.assertIn("EnvironmentFile=/etc/clippilot/clippilot.env", unit)

    def test_caddy_upload_limit_is_above_the_apps(self):
        caddy = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
        self.assertIn("__SITE__ {", caddy)
        caddy_mb = int(re.search(r"max_size (\d+)MB", caddy).group(1))
        self.assertGreater(caddy_mb, int(_env_example()["CLIPPILOT_MAX_UPLOAD_MB"]))
        self.assertIn("reverse_proxy 127.0.0.1:8000", caddy)

    def test_scripts_use_unix_line_endings_and_strict_mode(self):
        for f in DEPLOY.glob("*.sh"):
            data = f.read_bytes()
            self.assertNotIn(b"\r\n", data, f.name)
            if f.name != "common.sh":
                self.assertTrue(data.startswith(b"#!/usr/bin/env bash"), f.name)
                self.assertRegex(data.decode(), r"set -E?euo pipefail", f.name)
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("*.sh text eol=lf", attrs)

    def test_secrets_file_is_never_committed(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env", ignore)
        self.assertFalse((DEPLOY / "clippilot.env").exists())


class UrlImportPolicy(unittest.TestCase):
    def _check(self, mode, admin, auth=True):
        P.set_request_admin(admin)
        with mock.patch.object(config, "AUTH_ENABLED", auth), mock.patch.object(config, "URL_IMPORT", mode):
            return P.url_import_status()["allowed"]

    def test_desktop_mode_always_allowed(self):
        self.assertTrue(self._check("off", False, auth=False))

    def test_admin_only(self):
        self.assertTrue(self._check("admin", True))
        self.assertFalse(self._check("admin", False))
        self.assertFalse(self._check("admin", None))

    def test_everyone_and_off(self):
        self.assertTrue(self._check("everyone", False))
        self.assertFalse(self._check("off", True))

    def test_message_says_what_to_do(self):
        P.set_request_admin(False)
        with mock.patch.object(config, "AUTH_ENABLED", True), mock.patch.object(config, "URL_IMPORT", "admin"):
            self.assertIn("Upload the video file", P.url_import_status()["message"])


if __name__ == "__main__":
    unittest.main()
