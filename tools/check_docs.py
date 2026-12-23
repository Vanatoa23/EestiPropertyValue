"""Check the documentation: required files, local links and anchors, and content that must not be published."""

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
# Only plain inline links without titles or spaces are allowed, so that every link can be checked.
# Link syntax inside inline code is checked too; put examples in a fenced block.
LINK = re.compile(r"\]\(([^()\s<>]+)\)")
OTHER_LINK = re.compile(r"\]\((?![^()\s<>]+\))|\]\s*\[|^[\s>*+-]*\[[^\]]+\]:|<a\s", re.M | re.I)
FENCE = re.compile(r"^```.*?^```$", re.M | re.S)


def headings(text):
    """Return the GitHub anchor of every # heading."""
    found = []
    for heading in re.findall(r"^#+ (.+)$", text, re.M):
        found.append(re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-"))
    return found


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
        prose = FENCE.sub("", text)
        if OTHER_LINK.search(prose):
            issues.append(f"{name}: use plain [text](target) links only")
        found = headings(prose)
        if len(found) != len(set(found)):
            issues.append(f"{name}: duplicate heading")
        for target in LINK.findall(prose):
            if re.match(r"[a-z]+:", target):
                continue
            file_part, _, anchor = target.partition("#")
            linked = (path.parent / file_part) if file_part else path
            if not (linked.is_file() or (linked.is_dir() and not anchor)):
                issues.append(f"{name}: broken link {target}")
            elif anchor and anchor not in headings(FENCE.sub("", linked.read_text(encoding="utf-8"))):
                issues.append(f"{name}: missing anchor {target}")
    return issues


if __name__ == "__main__":
    found = problems(ROOT)
    print("\n".join(found) if found else "Documentation checks passed.")
    sys.exit(bool(found))
