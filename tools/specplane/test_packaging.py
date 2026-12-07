#!/usr/bin/env python3
"""Tests for the specplane/ Python package layout, wheel hygiene, and classifiers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KIT = ROOT.parent.parent

os.environ.setdefault("SPECPLANE_TELEMETRY", "0")


def _build_wheel(dist_dir: Path) -> Path:
    uv = shutil.which("uv")
    if uv:
        subprocess.run(
            [
                uv,
                "build",
                "--wheel",
                "--offline",
                "--no-build-isolation",
                "--out-dir",
                str(dist_dir),
                str(KIT),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--no-build-isolation",
                "--wheel-dir",
                str(dist_dir),
                str(KIT),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    return next(dist_dir.glob("specplane-*.whl"))


class PackagingTests(unittest.TestCase):
    def test_pyproject_entrypoint_and_classifiers(self) -> None:
        data = tomllib.loads((KIT / "pyproject.toml").read_text(encoding="utf-8"))
        project = data["project"]
        self.assertEqual(project["scripts"]["specplane"], "specplane.cli:main")
        classifiers = project.get("classifiers") or []
        self.assertTrue(classifiers, "pyproject.toml missing project.classifiers")
        self.assertEqual(classifiers[0], "Development Status :: 3 - Alpha")
        self.assertEqual(
            data["tool"]["setuptools"]["packages"],
            ["specplane", "specplane._specplane_kit"],
        )

    def test_wheel_namespace_and_collision_immunity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist"
            whl = _build_wheel(dist_dir)
            with zipfile.ZipFile(whl) as zf:
                names = zf.namelist()
                top_levels = [n for n in names if n.endswith("/top_level.txt")]
                self.assertEqual(len(top_levels), 1, top_levels)
                self.assertEqual(zf.read(top_levels[0]).decode("utf-8"), "specplane\n")
                for name in names:
                    self.assertTrue(
                        name.startswith("specplane/") or name.startswith("specplane-"),
                        f"unexpected top-level wheel entry: {name}",
                    )
                self.assertIn("specplane/__init__.py", names)
                self.assertIn("specplane/__main__.py", names)
                self.assertIn("specplane/cli.py", names)
                self.assertIn("specplane/_specplane_kit/specplane/dialect.md", names)
                self.assertIn(
                    "specplane/_specplane_kit/examples/tiny-saas/specs/capabilities/capability.authentication.yaml",
                    names,
                )
                self.assertFalse(
                    any("core_prompt/archived/" in n for n in names),
                    "archived schema prompts should not be bundled in wheel",
                )
                self.assertFalse(
                    any(n.startswith("specplane/test_") for n in names),
                    [n for n in names if n.startswith("specplane/test_")],
                )
                self.assertFalse(
                    any("capability.specplane_" in n or "/testdata/" in n for n in names),
                    "kernel specs or testdata leaked into wheel",
                )

                site_dir = tmp_path / "site"
                site_dir.mkdir()
                zf.extractall(site_dir)

            # Drop hostile top-level modules matching old loose filenames to prove
            # package-relative imports under specplane.* never touch them.
            for mod in ("cli.py", "view.py", "validate.py", "kernel.py", "telemetry.py"):
                (site_dir / mod).write_text(
                    f"raise RuntimeError('collision with top-level {mod}')\n",
                    encoding="utf-8",
                )

            env = os.environ.copy()
            env["PYTHONPATH"] = str(site_dir)
            env["SPECPLANE_TELEMETRY"] = "0"
            script = (
                "import specplane, specplane.cli, specplane.view, specplane.mcp_stdio; "
                "assert specplane.view.assets_dir().is_dir(); "
                f"rc = specplane.cli.main(['validate', '--spec-root', {str(KIT / 'examples' / 'tiny-saas' / 'specs')!r}]); "
                "assert rc == 0, rc"
            )
            proc = subprocess.run(
                [sys.executable, "-c", script],
                cwd=str(KIT),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
