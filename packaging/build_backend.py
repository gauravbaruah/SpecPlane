"""PEP 517 backend: copy the kit into the wheel so `uvx specplane init` works."""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools.build_meta import (  # noqa: F401
    build_editable as _build_editable,
    build_sdist as _build_sdist,
    build_wheel as _build_wheel,
    get_requires_for_build_editable as _get_requires_for_build_editable,
    get_requires_for_build_sdist,
    get_requires_for_build_wheel as _get_requires_for_build_wheel,
    prepare_metadata_for_build_editable as _prepare_metadata_for_build_editable,
    prepare_metadata_for_build_wheel as _prepare_metadata_for_build_wheel,
)

from bundle_kit import BUNDLE, ROOT, populate_bundle


def _clean_stale_build_kit(root: Path | None = None) -> None:
    """Remove cached build/lib/specplane/_specplane_kit so deleted kit files never leak into wheels."""
    stale_dir = (root or ROOT) / "build" / "lib" / "specplane" / "_specplane_kit"
    if stale_dir.exists():
        shutil.rmtree(stale_dir)


def _ensure_package() -> None:
    """Stub so setuptools egg_info can see packages=['_specplane_kit'] before populate."""
    BUNDLE.mkdir(parents=True, exist_ok=True)
    init = BUNDLE / "__init__.py"
    if not init.exists():
        init.write_text("# bundled kit root for wheel installs\n", encoding="utf-8")


def get_requires_for_build_wheel(config_settings=None):
    _ensure_package()
    return _get_requires_for_build_wheel(config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    _ensure_package()
    return _prepare_metadata_for_build_wheel(metadata_directory, config_settings)


def get_requires_for_build_editable(config_settings=None):
    _ensure_package()
    return _get_requires_for_build_editable(config_settings)


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    _ensure_package()
    return _prepare_metadata_for_build_editable(metadata_directory, config_settings)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    populate_bundle()
    _clean_stale_build_kit()
    return _build_wheel(wheel_directory, config_settings, metadata_directory)


def build_sdist(sdist_directory, config_settings=None):
    populate_bundle()
    _clean_stale_build_kit()
    return _build_sdist(sdist_directory, config_settings)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    _ensure_package()
    settings = dict(config_settings or {})
    settings.setdefault("editable_mode", "strict")
    return _build_editable(wheel_directory, settings, metadata_directory)
