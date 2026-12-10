"""Every Home Assistant test must fail without the runtime, never skip."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HA_IMPORT = re.compile(r"^\s*(?:from|import)\s+homeassistant\b", re.MULTILINE)
BLOCKED = "raise ImportError('Blocked by the workflow contract: no runtime')\n"


class HomeAssistantRuntimeGuard(unittest.TestCase):
    def test_every_ha_test_fails_without_home_assistant(self):
        """Reject a new HA test that skips when REQUIRE_HA_RUNTIME=1 and HA is absent."""
        tests = sorted(
            path
            for path in (ROOT / "tests").glob("test_*.py")
            if HA_IMPORT.search(path.read_text(encoding="utf-8"))
        )
        self.assertTrue(tests, "Expected Home Assistant test modules")
        with tempfile.TemporaryDirectory(prefix="ha-runtime-guard-") as stub:
            stub_root = Path(stub)
            # A stub module that raises makes the runtime absent even on a
            # developer machine that has Home Assistant installed.
            (stub_root / "homeassistant.py").write_text(BLOCKED, encoding="utf-8")
            (stub_root / "aiohttp").mkdir()
            (stub_root / "aiohttp/__init__.py").write_text(BLOCKED, encoding="utf-8")
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("PYTHON")
            }
            environment["PYTHONPATH"] = stub
            environment["REQUIRE_HA_RUNTIME"] = "1"
            silent = []
            for path in tests:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        "tests",
                        "-p",
                        path.name,
                    ],
                    cwd=ROOT,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if result.returncode == 0:
                    silent.append(path.name)
            self.assertEqual(
                silent,
                [],
                "These test modules skip without Home Assistant instead of failing: "
                + ", ".join(silent),
            )
