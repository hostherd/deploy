"""Talk to the GitHub Actions runner: step outputs, annotations and the job summary."""

import os
import secrets
from pathlib import Path


def work_folder() -> Path:
    """Where the action's steps leave files for each other."""
    folder = Path(os.environ["RUNNER_TEMP"]) / "hostherd"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def set_outputs(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for name, value in values.items():
            # A random delimiter, so no value can end the block early.
            delimiter = f"HOSTHERD_{secrets.token_hex(8)}"
            out.write(f"{name}<<{delimiter}\n{value}\n{delimiter}\n")


def add_summary(markdown: str) -> None:
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        out.write(markdown + "\n")


def _escaped(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def error(message: str, file: str = "") -> None:
    where = f" file={file}" if file else ""
    print(f"::error{where}::{_escaped(message)}", flush=True)


def warning(message: str) -> None:
    print(f"::warning::{_escaped(message)}", flush=True)


def notice(message: str) -> None:
    print(f"::notice::{_escaped(message)}", flush=True)
