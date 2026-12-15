"""Shared test setup: the action's scripts on the import path, and sample sites as Git repositories."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITES = Path(__file__).resolve().parent / "sites"
sys.path.insert(0, str(ROOT / "scripts"))

# Git without the developer's own settings (commit signing, hooks).
GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
COMMIT_MESSAGE = "Add hero"


def git(folder: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(folder), *arguments],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **GIT_ENV},
    ).stdout.strip()


@pytest.fixture
def site_repository(tmp_path):
    """A sample site from tests/sites, committed in a fresh repository, as a checkout leaves it."""

    def make(name: str) -> Path:
        workspace = tmp_path / "workspace"
        shutil.copytree(SITES / name, workspace)
        git(workspace, "init", "-q", "-b", "main")
        git(workspace, "add", "--all")
        git(
            workspace,
            "-c", "user.name=Octo Cat",
            "-c", "user.email=octocat@example.com",
            "commit", "-q", "-m", COMMIT_MESSAGE,
        )
        return workspace

    return make
