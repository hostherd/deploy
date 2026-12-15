"""Build the site with its environment's public values, and say which folder holds it.

Usage: build.py <environment this run publishes, or "">
Run from the repository's root after read_config.py. Writes the step output site.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from runner import error, notice, set_outputs, work_folder

# A run that publishes nowhere builds as production would.
FALLBACK_ENVIRONMENT = "production"
# Repository files that are never part of the site when it is published as it is.
NOT_THE_SITE = (":(exclude).git*", ":(exclude)hostherd.yaml")


def build_values(environments: dict, environment: str) -> tuple[str, dict]:
    """(the environment whose values the build gets, the values)."""
    chosen = environment or FALLBACK_ENVIRONMENT
    if environment and environments and environment not in environments:
        notice(
            f"hostherd.yaml has build values for {', '.join(sorted(environments))}, "
            f"but none for {environment}, which this run publishes."
        )
    return chosen, environments.get(chosen, {})


def export_repository_files(destination: Path) -> None:
    """The committed files, without Git's own and HostHerd's."""
    destination.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(
        ["git", "archive", "--format=tar", "HEAD", "--", ".", *NOT_THE_SITE], stdout=subprocess.PIPE
    )
    unpack = subprocess.run(["tar", "-x", "-C", str(destination)], stdin=archive.stdout)
    if archive.wait() or unpack.returncode:
        raise RuntimeError("Couldn't copy the repository's files: the lines above say why.")


def main() -> int:
    settings = json.loads((work_folder() / "settings.json").read_text())
    build = settings["build"]
    if build["output"] == ".":
        site = work_folder() / "site"
        try:
            export_repository_files(site)
        except RuntimeError as failure:
            error(str(failure))
            return 1
        print("Nothing to build: the site is the repository's files as they are.")
        set_outputs(site=str(site))
        return 0

    if build["command"]:
        chosen, values = build_values(settings["environments"], sys.argv[1] if len(sys.argv) > 1 else "")
        if values:
            print(f"Build values from environments.{chosen}.env: {', '.join(sorted(values))}")
        print(f"Running: {build['command']}", flush=True)
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", build["command"]], env={**os.environ, **values})
        if result.returncode:
            error(
                f"The build failed (exit code {result.returncode}). It ran: {build['command']} "
                "The lines above say why; the same command on your computer shows it too."
            )
            return 1
    else:
        print(f"Nothing to build: the site is the folder {build['output']}/ as it is.")
    set_outputs(site=build["output"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
