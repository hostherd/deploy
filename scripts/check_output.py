"""Check the built folder can be served as HostHerd serves it, then stamp it with its release.

Usage: check_output.py <site folder> <not_found page or ""> <release> <commit> <environment or "">
Exits 1 with one ::error line per problem. The limits are the server's own.
"""

import json
import os
import sys
from pathlib import Path

from runner import error

MAX_FILES = 100_000
MAX_BYTES = 2 << 30
# Files a build sometimes copies by mistake; they hold secrets or the repository.
NEVER_PUBLISH = {".env", ".git", ".npmrc", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
# Checked by content: a .key can also be a Keynote file, a .pem a public certificate.
KEY_SUFFIXES = (".pem", ".key")


def is_private_key(path: Path) -> bool:
    if not path.name.endswith(KEY_SUFFIXES) or not path.is_file() or path.is_symlink():
        return False
    with open(path, "rb") as file:
        return b"PRIVATE KEY-----" in file.read(100)


def must_not_publish(path: Path) -> bool:
    name = path.name
    return name in NEVER_PUBLISH or name.startswith(".env.") or is_private_key(path)


def problems_in(output: Path, not_found: str) -> list[str]:
    if not output.is_dir():
        return [
            f"The build wrote no folder '{output}'. If it writes the site elsewhere, set "
            "build.output in hostherd.yaml to that folder."
        ]
    found = []
    if not (output / "index.html").is_file():
        found.append(f"'{output}' has no index.html: the home page would be missing.")
    if not_found and not (output / not_found.lstrip("/")).is_file():
        found.append(f"serve.not_found is {not_found}, but the build wrote no '{output}{not_found}'.")
    files = 0
    size = 0
    root = output.resolve()
    for folder, dirs, names in os.walk(output):
        for name in [*dirs, *names]:
            path = Path(folder, name)
            relative = path.relative_to(output)
            if must_not_publish(path):
                found.append(f"'{relative}' must not be published: remove it from the build.")
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                found.append(f"'{relative}' links outside the site.")
        for name in names:
            files += 1
            size += Path(folder, name).lstat().st_size
    if files > MAX_FILES:
        found.append(f"The site has {files} files; at most {MAX_FILES} fit.")
    if size > MAX_BYTES:
        found.append(f"The site is {size >> 20} MiB; at most {MAX_BYTES >> 20} MiB fit.")
    return found


def main() -> int:
    output, not_found, release, commit, environment = sys.argv[1:6]
    folder = Path(output)
    problems = problems_in(folder, not_found)
    for problem in problems:
        error(problem)
    if problems:
        return 1
    stamp = folder / ".well-known" / "hostherd.json"
    stamp.parent.mkdir(exist_ok=True)
    stamp.write_text(
        json.dumps({"release": release, "commit": commit, "environment": environment}) + "\n"
    )
    print(f"The site in '{output}' passes the checks, stamped as {release}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
