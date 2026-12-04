"""Before a push to the public repository: is anything private in it?

    python scripts/check_push.py            (what would go to origin/main)
    python scripts/check_push.py --all      (every commit there is)

Looks at the files git tracks and at every version of every file in the commits that would be pushed,
because something added and taken out again is still in the history. Nothing is sent anywhere, and no
secret is printed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PRIVATE_NAME = re.compile(
    r"^data/|\.(?:db|sqlite3?|db-journal|db-wal|db-shm|partial|pem|key|p12)$|(?:^|/)(?:\.token|\.url|\.env|\.dev\.vars|\.npmrc)"
    r"|(?:^|/)(?:seed|restore|backup|calories|calorie-log|connector)[\w.-]*\.(?:sql|md|txt|log|json|csv|zip)$|(?:^|/)IDEAS\.md$|(?:^|/)worklog\.md$|qr[\w-]*\.png$",
    re.I,
)
SQLITE = b"SQLite format 3\x00"
SECRETS = [
    (re.compile(rb"/mcp/[\w-]{30,}"), "a connector link with its token"),
    (re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(rb"\b(?:ghp_|gho_|github_pat_|sk-ant-|xox[abp]-|AKIA)[\w-]{16,}"), "an access key"),
    (re.compile(rb"(?i)\b(?:MCP_TOKEN(?:_\d)?|NTFY_TOPIC(?:_\d)?|CLOUDFLARE_API_TOKEN)\s*[=:]\s*[\"']?[\w-]{20,}"), "a secret's value"),
]


def git(*arguments: str, root: Path = ROOT) -> bytes:
    return subprocess.run(["git", *arguments], cwd=root, capture_output=True, check=True).stdout


def own_secrets(root: Path) -> list[bytes]:
    """The tokens and the address in data/, to look for word for word."""
    found = []
    for path in [*root.glob("data/.token*"), root / "data" / ".url"]:
        if path.is_file() and len(value := path.read_bytes().strip()) >= 12:
            found.append(value)
    return found


def problems_in(name: str, content: bytes, secrets: list[bytes]) -> list[str]:
    found = []
    if PRIVATE_NAME.search(name):
        found.append("a private file by its name")
    if content.startswith(SQLITE):
        found.append("a database")
    found += [what for pattern, what in SECRETS if pattern.search(content)]
    if any(secret in content for secret in secrets):
        found.append("a token or the address from data/")
    return found


def check(root: Path = ROOT, everything: bool = False, base: str = "origin/main") -> tuple[list[str], int]:
    """(what is wrong, how many versions of files were looked at)"""
    secrets = own_secrets(root)
    wrong: list[str] = []
    for name in git("ls-files", "-z", root=root).decode("utf-8").split("\0"):
        if name and PRIVATE_NAME.search(name):
            wrong.append(f"{name}: a private file by its name, tracked now")
    seen: set[str] = set()
    for line in git("rev-list", "--objects", *(["--all"] if everything else ["HEAD", f"^{base}"]), root=root).decode("utf-8").splitlines():
        blob, _, name = line.partition(" ")
        if not name or blob in seen or git("cat-file", "-t", blob, root=root).strip() != b"blob":
            continue
        seen.add(blob)
        wrong += [f"{name} ({blob[:8]}): {what}" for what in problems_in(name, git("cat-file", "blob", blob, root=root), secrets)]
    messages = git("log", "--format=%B%an%ae", *(["--all"] if everything else [f"{base}..HEAD"]), root=root)
    wrong += [f"a commit message: {what}" for what in problems_in("", messages, secrets)]
    return list(dict.fromkeys(wrong)), len(seen)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="every commit, not only the ones that would be pushed")
    parser.add_argument("--base", default="origin/main")
    args = parser.parse_args()
    wrong, looked_at = check(everything=args.all, base=args.base)
    for line in wrong:
        print("PRIVATE", line)
    print(f"{looked_at} versions of files looked at, " + (f"{len(wrong)} problems: don't push" if wrong else "nothing private"))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
