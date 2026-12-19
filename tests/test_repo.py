"""The repository's own invariants: versions agree, the manifest is complete, and the
plugin folder holds only what users should receive."""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"


def manifest():
    return json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())


def newest_changelog_version():
    match = re.search(r"^## (\S+) — \d{4}-\d{2}-\d{2}$", (ROOT / "CHANGELOG.md").read_text(), re.M)
    assert match, "CHANGELOG.md needs a '## X.Y.Z — YYYY-MM-DD' heading"
    return match.group(1)


def test_versions_agree():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert manifest()["version"] == pyproject == newest_changelog_version()


def test_manifest_has_what_the_marketplace_shows():
    data = manifest()
    assert data["name"] == "worklog"
    assert re.fullmatch(r"\d+\.\d+\.\d+", data["version"])
    for field in ("description", "author", "license", "homepage", "repository"):
        assert data.get(field), f"plugin.json is missing {field}"
    assert data["license"] == "MIT"


def test_plugin_folder_ships_no_repo_tooling():
    shipped = {p.relative_to(PLUGIN).parts[0] for p in PLUGIN.rglob("*")}
    assert not shipped & {"tests", "docs", "scripts", "CLAUDE.md", "pyproject.toml"}


def test_license_is_mit():
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")


def test_the_lock_file_names_only_the_public_package_index():
    """uv writes whichever index the machine is set up with, and a work one isn't public."""
    sources = re.findall(r'registry = "([^"]*)"', (ROOT / "uv.lock").read_text())
    assert set(sources) == {"https://pypi.org/simple"}
