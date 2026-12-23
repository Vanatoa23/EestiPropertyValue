"""Check the documentation: required files, local links, and content that must not be published."""

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
REQUIRED = ["README.md"] + [
    f"docs/{name}.md" for name in ("architecture", "sources", "methodology", "evaluation", "limitations")
]
FORBIDDEN = {
    "local user path": re.compile(r"[A-Za-z]:[\\/]Users[\\/]|/home/\w+/"),
    "private key": re.compile("-----BEGIN [A-Z ]*PRIVATE " + "KEY-----"),
    "access token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16})\b"),
    "email address": re.compile(r"\b[\w.+-]+@[\w-]+\.[a-z]{2,}\b"),
}
# Deliberately strict: a link is [text](file) or [text](https://...). Nothing else that could form a link is allowed,
# not even in code, so no Markdown parsing is needed.
LINK = re.compile(r"\]\(([^()\s<>#\\]+)\)")
OTHER_LINK = re.compile(r"\]\((?![^()\s<>#\\]+\))|\]\s*\[|\]:|\\\]|<a\b", re.I)


def problems(root):
    issues = [f"{name}: required file is missing" for name in REQUIRED if not (root / name).is_file()]
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode("utf-8")
    for name in filter(None, listed.split("\0")):
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            issues.append(f"{name}: not UTF-8 text")
            continue
        for label, pattern in FORBIDDEN.items():
            if pattern.search(text):
                issues.append(f"{name}: contains a {label}")
        if path.suffix != ".md":
            continue
        if OTHER_LINK.search(text):
            issues.append(f"{name}: use only [text](file) or [text](https://...) links")
        for target in LINK.findall(text):
            if not target.startswith("https://") and not (path.parent / target).is_file():
                issues.append(f"{name}: broken link {target}")
    return issues


if __name__ == "__main__":
    found = problems(ROOT)
    print("\n".join(found) if found else "Documentation checks passed.")
    sys.exit(bool(found))
