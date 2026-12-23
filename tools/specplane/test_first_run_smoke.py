#!/usr/bin/env python3
"""Black-box CLI & wheel smoke tests for the first-run user experience."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KIT = ROOT.parent.parent


def _install_wheel_venv(tmp_path: Path) -> tuple[Path, Path]:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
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
    whl = next(dist_dir.glob("specplane-*.whl"))

    venv_dir = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    py_bin = venv_dir / "bin" / "python"
    specplane_bin = venv_dir / "bin" / "specplane"

    if uv:
        subprocess.run(
            [
                uv,
                "pip",
                "install",
                "--python",
                str(py_bin),
                "--offline",
                "--no-deps",
                str(whl),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        subprocess.run(
            [str(py_bin), "-m", "pip", "install", "--no-deps", str(whl)],
            check=True,
            capture_output=True,
            text=True,
        )
    # Symlink yaml from current interpreter's site-packages if `--no-deps` skipped pyyaml.
    check_yaml = subprocess.run(
        [str(py_bin), "-c", "import yaml"],
        capture_output=True,
        text=True,
    )
    if check_yaml.returncode != 0:
        import yaml  # type: ignore[import-untyped]

        src_yaml_pkg = Path(yaml.__file__).resolve().parent
        target_site = Path(
            subprocess.check_output(
                [str(py_bin), "-c", "import site; print(site.getsitepackages()[0])"],
                text=True,
            ).strip()
        )
        os.symlink(src_yaml_pkg, target_site / "yaml")
        for extra in src_yaml_pkg.parent.glob("_yaml*"):
            dest_extra = target_site / extra.name
            if not dest_extra.exists():
                os.symlink(extra, dest_extra)

    return specplane_bin, py_bin


class FirstRunSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls._tmp.name)
        cls.specplane_bin, cls.py_bin = _install_wheel_venv(cls.tmp_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _run(
        self,
        args: list[str],
        *,
        cwd: Path,
        home: Path,
        module: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["SPECPLANE_HOME"] = str(home)
        env["HOME"] = str(home)
        env["SPECPLANE_PROJECT_DIR"] = str(cwd)
        env.pop("SPECPLANE_TELEMETRY", None)
        cmd = [str(self.py_bin), "-m", "specplane", *args] if module else [str(self.specplane_bin), *args]
        return subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, check=False)

    def test_version_help_and_usage_defaults(self) -> None:
        home = self.tmp_path / "home_meta"
        cwd = self.tmp_path / "cwd_meta"
        cwd.mkdir(exist_ok=True)
        events_file = home / "events" / "events.jsonl"

        ver = self._run(["--version"], cwd=cwd, home=home)
        self.assertEqual(ver.returncode, 0, ver.stdout + ver.stderr)
        self.assertEqual(ver.stdout.strip(), "specplane 0.1.0a12")

        ver_short = self._run(["-V"], cwd=cwd, home=home)
        self.assertEqual(ver_short.returncode, 0, ver_short.stdout + ver_short.stderr)
        self.assertEqual(ver_short.stdout.strip(), "specplane 0.1.0a12")

        ver_mod = self._run(["--version"], cwd=cwd, home=home, module=True)
        self.assertEqual(ver_mod.returncode, 0, ver_mod.stdout + ver_mod.stderr)
        self.assertEqual(ver_mod.stdout.strip(), "specplane 0.1.0a12")

        help_cli = self._run(["--help"], cwd=cwd, home=home)
        self.assertEqual(help_cli.returncode, 0)
        self.assertTrue(help_cli.stdout.startswith("usage: specplane "), help_cli.stdout)
        self.assertNotIn("telemetry", help_cli.stdout)

        help_mod = self._run(["--help"], cwd=cwd, home=home, module=True)
        self.assertEqual(help_mod.returncode, 0)
        self.assertTrue(help_mod.stdout.startswith("usage: specplane "), help_mod.stdout)
        self.assertNotIn("__main__.py", help_mod.stdout)
        self.assertNotIn("telemetry", help_mod.stdout)

        # Neither --version nor --help may log telemetry events.
        self.assertFalse(events_file.exists(), "meta flags should not write telemetry events")

        # Bare `specplane usage` and hidden `specplane telemetry` default to status.
        bare_usage = self._run(["usage"], cwd=cwd, home=home)
        self.assertEqual(bare_usage.returncode, 0, bare_usage.stdout + bare_usage.stderr)
        self.assertIn("usage: on", bare_usage.stdout)
        self.assertIn("upload: never", bare_usage.stdout)

        bare_tel = self._run(["telemetry"], cwd=cwd, home=home)
        self.assertEqual(bare_tel.returncode, 0, bare_tel.stdout + bare_tel.stderr)
        self.assertIn("usage: on", bare_tel.stdout)

    def test_fresh_repo_slim_init_quiet_check_sync_and_uninstall(self) -> None:
        home = self.tmp_path / "home_fresh"
        repo = self.tmp_path / "fresh_repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)

        init_res = self._run(["init"], cwd=repo, home=home)
        self.assertEqual(init_res.returncode, 0, init_res.stdout + init_res.stderr)
        self.assertIn("wrote CLAUDE.md (@AGENTS.md)", init_res.stdout)
        self.assertIn("local usage log: on, never uploaded", init_res.stdout)
        self.assertIn("Map what's already in this repo", init_res.stdout)
        self.assertNotIn("Phase 1 capability", init_res.stdout)

        files = [p for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts]
        total_bytes = sum(p.stat().st_size for p in files)
        self.assertLess(len(files), 75, f"too many files created by default init: {len(files)}")
        self.assertLess(total_bytes, 1_000_000, f"default init too large: {total_bytes} bytes")
        self.assertFalse((repo / "tools" / "specplane").exists())
        self.assertFalse((repo / "specplane" / "core_prompt" / "archived").exists())

        # Quiet first check_sync on fresh initialized git repo.
        cs = self._run(["check_sync"], cwd=repo, home=home)
        self.assertEqual(cs.returncode, 0, cs.stdout + cs.stderr)
        self.assertNotIn("unmapped_changed", cs.stdout)
        self.assertNotIn("legacy", cs.stdout)
        self.assertIn("No specs yet — ask your agent:", cs.stdout)

        # Plain-English empty output in list_gaps and validate.
        lg = self._run(["list_gaps"], cwd=repo, home=home)
        self.assertEqual(lg.returncode, 0, lg.stdout + lg.stderr)
        self.assertIn("No specs yet — ask your agent:", lg.stdout)
        self.assertNotIn("phase1_no_join", lg.stdout)

        val = self._run(["validate"], cwd=repo, home=home)
        self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
        self.assertIn("Checked 0 spec(s): 0 error(s), 0 warning(s).", val.stdout)
        self.assertIn("No specs yet — ask your agent:", val.stdout)

        bl = self._run(["blast", "capability.foo"], cwd=repo, home=home)
        self.assertEqual(bl.returncode, 1)
        self.assertIn("not found: capability.foo", bl.stderr)
        self.assertIn("no specs yet", bl.stderr)

    def test_existing_agents_and_claude_uninstall_round_trip(self) -> None:
        home = self.tmp_path / "home_roundtrip"
        repo = self.tmp_path / "existing_repo"
        repo.mkdir()
        orig_agents = "# Custom Agents\n\nKeep my instructions.\n"
        orig_claude = "# Custom Claude\n\nFollow team rules.\n"
        (repo / "AGENTS.md").write_text(orig_agents, encoding="utf-8")
        (repo / "CLAUDE.md").write_text(orig_claude, encoding="utf-8")

        init_res = self._run(["init"], cwd=repo, home=home)
        self.assertEqual(init_res.returncode, 0, init_res.stdout + init_res.stderr)
        self.assertIn("appended @AGENTS.md to CLAUDE.md", init_res.stdout)
        self.assertIn("@AGENTS.md", (repo / "CLAUDE.md").read_text(encoding="utf-8"))

        # Running a normal command creates .specplane/project_id.
        self.assertEqual(self._run(["usage"], cwd=repo, home=home).returncode, 0)
        self.assertTrue((repo / ".specplane" / "project_id").is_file())

        # Uninstall must remove @AGENTS.md and .specplane/, and uninstall's own
        # telemetry hook must NOT recreate .specplane/project_id.
        un_res = self._run(["uninstall"], cwd=repo, home=home)
        self.assertEqual(un_res.returncode, 0, un_res.stdout + un_res.stderr)
        self.assertEqual((repo / "AGENTS.md").read_text(encoding="utf-8"), orig_agents)
        self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), orig_claude)
        self.assertFalse((repo / ".specplane").exists())
        self.assertTrue((repo / "specs").is_dir())

    def test_example_tiny_saas_and_closest_id_suggestions(self) -> None:
        home = self.tmp_path / "home_example"
        repo = self.tmp_path / "example_repo"
        repo.mkdir()

        init_res = self._run(["init", "--example", "tiny-saas"], cwd=repo, home=home)
        self.assertEqual(init_res.returncode, 0, init_res.stdout + init_res.stderr)
        self.assertTrue((repo / "specs" / "capabilities" / "capability.authentication.yaml").is_file())
        self.assertTrue((repo / "src" / "auth.py").is_file())

        val = self._run(["validate"], cwd=repo, home=home)
        self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
        self.assertIn("Checked 9 spec(s): 0 error(s)", val.stdout)

        bl = self._run(["blast", "capability.authen"], cwd=repo, home=home)
        self.assertEqual(bl.returncode, 1)
        self.assertIn("not found: capability.authen (closest:", bl.stderr)
        self.assertIn("capability.authentication", bl.stderr)


if __name__ == "__main__":
    unittest.main()
