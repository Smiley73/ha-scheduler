"""Tests for scripts/sync_ha_constraints.py (dev tooling, not the integration)."""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "sync_ha_constraints.py"
_SPEC = importlib.util.spec_from_file_location("sync_ha_constraints", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
sync = importlib.util.module_from_spec(_SPEC)
sys.modules["sync_ha_constraints"] = sync
_SPEC.loader.exec_module(sync)


def test_parse_constraints_skips_comments_and_blanks() -> None:
    """Comment-only lines, inline comments and blanks are dropped."""
    text = "# header\n\naiohttp==3.13.0  # trailing\n   \nmultidict>=6.0.2\n"
    assert sync.parse_constraints(text) == ["aiohttp==3.13.0", "multidict>=6.0.2"]


def test_parse_constraints_keeps_markers_and_ranges() -> None:
    """Markers, ranges, `<` and `!=` entries pass through as written."""
    text = (
        'dbus-fast==5.0.22; sys_platform == "linux"\n'
        "typing-extensions>=4.16.0,<5.0\n"
        "caio<0.12.3\n"
        "tenacity!=8.4.0\n"
    )
    assert sync.parse_constraints(text) == [
        'dbus-fast==5.0.22; sys_platform == "linux"',
        "typing-extensions>=4.16.0,<5.0",
        "caio<0.12.3",
        "tenacity!=8.4.0",
    ]


@pytest.mark.parametrize(
    "line",
    [
        "-c other.txt",
        "--index-url https://example.invalid",
        "pkg @ https://example.invalid/p.whl",
    ],
)
def test_parse_constraints_rejects_non_requirements(line: str) -> None:
    """A format change in HA's file fails loudly instead of dropping lines."""
    with pytest.raises(sync.SyncError):
        sync.parse_constraints(line)


def test_exact_pins() -> None:
    """Only a single unmarked `==` without wildcard counts as an exact pin."""
    requires = [
        "aiohttp==3.13.0",
        "Jinja2==3.1.6",
        "SQLAlchemy[asyncio]==2.0.0",
        "pydantic (==2.13.5)",
        "numpy==2.*",
        "anyio>=4.0",
        "httpx==0.28.1,<1",
        'uvloop==0.21.0; sys_platform != "win32"',
        "pyyaml===6.0",
    ]
    assert sync.exact_pins(requires) == {"aiohttp", "jinja2", "sqlalchemy", "pydantic"}


def test_build_block_filters_dedupes_and_sorts() -> None:
    """In-tree, not upstream-pinned entries only; sorted by canonical name."""
    constraints = [
        "multidict>=6.4.2",
        "PyNaCl==1.6.2",
        "aiohttp==3.13.0",
        "anyio==4.14.2",
        "multidict>=6.0.2",
        "anyio==4.14.2",
        "not-installed==1.0",
    ]
    tree = {"multidict", "pynacl", "aiohttp", "anyio"}
    assert sync.build_block(constraints, tree, pinned={"aiohttp"}) == [
        "anyio==4.14.2",
        "multidict>=6.0.2",
        "multidict>=6.4.2",
        "PyNaCl==1.6.2",
    ]


def test_block_round_trip() -> None:
    """The generated region parses back and replaces only itself."""
    text = f'[project]\nname = "x"\n\n[tool.uv]\n{sync.render_block([])}\n# after\n'
    updated = sync.replace_block(
        text, ["anyio==4.14.2", 'a==1; sys_platform == "linux"']
    )
    assert sync.read_block(updated) == [
        "anyio==4.14.2",
        'a==1; sys_platform == "linux"',
    ]
    assert updated.startswith('[project]\nname = "x"\n')
    assert updated.endswith("# after\n")


def test_missing_block_is_an_error() -> None:
    """A pyproject.toml without markers is reported, not silently appended."""
    with pytest.raises(sync.SyncError):
        sync.read_block('[project]\nname = "x"\n')


def test_violations_split_fixable_and_upstream() -> None:
    """Full-file check: block-governed drift fails, upstream pins only warn."""
    constraints = [
        "anyio==4.14.2",
        "pydantic==2.13.4",
        "multidict>=6.4.2",
        'winonly==1.0; sys_platform == "nonexistent"',
    ]
    packages: list[dict[str, Any]] = [
        {"name": "anyio", "version": "4.15.1"},
        {"name": "pydantic", "version": "2.13.5"},
        {"name": "multidict", "version": "7.0.0"},
        {"name": "winonly", "version": "2.0"},
    ]
    fixable, upstream = sync.violations(constraints, packages, pinned={"pydantic"})
    assert fixable == ["anyio 4.15.1 is locked, Home Assistant requires anyio==4.14.2"]
    assert upstream == [
        "pydantic 2.13.5 is locked, Home Assistant requires pydantic==2.13.4"
    ]


def test_uv_binary_prefers_uv_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The uv running the script wins over the copy HA installs in .venv."""
    monkeypatch.setenv("UV", "/opt/real/uv")
    assert sync.uv_binary() == "/opt/real/uv"


def test_bump_defaults_to_latest_and_restores_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No VERSION means PyPI's latest; a failed lock puts the block back."""
    original = f"[tool.uv]\n{sync.render_block(['anyio==4.14.2'])}\n"
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(original, encoding="utf-8")
    monkeypatch.setattr(sync, "PYPROJECT", pyproject)
    calls: list[tuple[str, ...]] = []

    def run_uv(*args: str) -> None:
        calls.append(args)
        if "--upgrade-package" in args:
            assert sync.read_block(pyproject.read_text(encoding="utf-8")) == []
            raise sync.SyncError("no solution")

    with (
        patch.object(
            sync,
            "load_lock",
            return_value=[{"name": sync.PHACC, "version": "0.13.375"}],
        ),
        patch.object(
            sync, "pypi_metadata", return_value={"info": {"version": "0.13.380"}}
        ),
        patch.object(sync, "run_uv", run_uv),
        pytest.raises(sync.SyncError),
    ):
        sync.bump(None)
    upgrade = ("--upgrade-package", f"{sync.PHACC}==0.13.380")
    assert calls == [("lock", *upgrade, "--upgrade-package", sync.HA), ("lock",)]
    assert pyproject.read_text(encoding="utf-8") == original


def _pypi(latest: str, releases: dict[str, str]) -> io.BytesIO:
    payload = {
        "info": {"version": latest},
        "releases": {
            version: [{"upload_time_iso_8601": uploaded}]
            for version, uploaded in releases.items()
        },
    }
    return io.BytesIO(json.dumps(payload).encode())


@pytest.mark.parametrize(
    ("latest", "releases", "expected"),
    [
        # up to date
        ("0.13.375", {"0.13.375": "2026-10-25T10:00:00.000000Z"}, 0),
        # newer, within grace
        ("0.13.380", {"0.13.380": "2026-12-05T10:00:00.000000Z"}, 0),
        # newer, stuck
        ("0.13.380", {"0.13.380": "2026-11-01T10:00:00.000000Z"}, 1),
        # stuck behind an old release although the latest one is recent
        (
            "0.13.380",
            {
                "0.13.370": "2026-10-07T10:00:00.000000Z",
                "0.13.376": "2026-11-01T10:00:00.000000Z",
                "0.13.380": "2026-12-05T10:00:00.000000Z",
            },
            1,
        ),
    ],
)
def test_freshness(latest: str, releases: dict[str, str], expected: int) -> None:
    """A newer phacc release older than the grace period fails the job."""
    now = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)
    with (
        patch.object(
            sync,
            "load_lock",
            return_value=[{"name": sync.PHACC, "version": "0.13.375"}],
        ),
        patch.object(
            sync.urllib.request, "urlopen", return_value=_pypi(latest, releases)
        ),
    ):
        assert sync.freshness(14, now=now) == expected
