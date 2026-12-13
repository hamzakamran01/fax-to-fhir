"""Repository guard used by pre-commit and CI.

``files`` mode (pre-commit, on staged text files):
  * blocks files from private locations (private/, CLAUDE.md, .claude/, .env, .docx)
  * blocks em dashes (project writing rule)
  * blocks AI attribution lines
  * blocks the canary PHI marker used by the log-leak test, outside the test itself

``commit-msg`` mode:
  * enforces Conventional Commits on the subject line
  * blocks AI attribution trailers
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

EM_DASH = chr(0x2014)
BLOCKED_PATH = re.compile(r"(^|/)(private/|\.claude/|CLAUDE(\.local)?\.md$|\.env$|.*\.docx$)")
AI_ATTRIBUTION = re.compile(
    r"(co-authored-by:.*(claude|anthropic|openai|copilot|chatgpt))"
    r"|(generated (with|by) .*(claude|chatgpt|copilot))"
    r"|(noreply@anthropic\.com)",
    re.IGNORECASE,
)
CANARY = "CANARY-PHI-"  # see docs/SECURITY.md, canary log test
CANARY_ALLOWED = ("infra/scripts/repo_guard.py", "docs/SECURITY.md")
CONVENTIONAL = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(\([a-z0-9][a-z0-9-]*\))?!?: \S.{0,98}$"
)
SKIP_SUFFIXES = (".lock", "pnpm-lock.yaml")
EM_DASH_EXEMPT = ("docs/PRD.md",)
# Eval outcomes quote OCR output verbatim; the writing rule is for prose, not data.
EM_DASH_EXEMPT_SUFFIXES = ("/outcomes.jsonl",)


def check_files(paths: list[str]) -> list[str]:
    errors: list[str] = []
    for raw in paths:
        path = raw.replace("\\", "/")
        if BLOCKED_PATH.search(path):
            errors.append(f"{path}: private or local-only file must not be committed")
            continue
        if path.endswith(SKIP_SUFFIXES):
            continue
        try:
            text = Path(raw).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        if path != "infra/scripts/repo_guard.py" and AI_ATTRIBUTION.search(text):
            errors.append(f"{path}: contains an AI attribution line")
        if (
            EM_DASH in text
            and path not in EM_DASH_EXEMPT
            and not path.endswith(EM_DASH_EXEMPT_SUFFIXES)
        ):
            line = next(i for i, ln in enumerate(text.splitlines(), 1) if EM_DASH in ln)
            errors.append(f"{path}:{line}: em dash found (writing rule: never use em dashes)")
        if CANARY in text and path not in CANARY_ALLOWED and "/tests/" not in path:
            errors.append(f"{path}: contains a PHI canary marker outside tests")
    return errors


def check_commit_msg(msg_file: str) -> list[str]:
    raw = Path(msg_file).read_text(encoding="utf-8").splitlines()
    lines = [ln for ln in raw if not ln.startswith("#")]
    errors: list[str] = []
    subject = lines[0] if lines else ""
    if not (CONVENTIONAL.match(subject) or subject.startswith(("Merge ", "Revert "))):
        errors.append(
            f"subject '{subject}' is not a Conventional Commit, e.g. 'feat(api): add upload'"
        )
    if EM_DASH in "\n".join(lines):
        errors.append("commit message contains an em dash")
    if AI_ATTRIBUTION.search("\n".join(lines)):
        errors.append("commit message contains an AI attribution trailer")
    return errors


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in {"files", "commit-msg"}:
        sys.stderr.write("usage: repo_guard.py files <paths...> | commit-msg <file>\n")
        return 2
    errors = check_files(argv[1:]) if argv[0] == "files" else check_commit_msg(argv[1])
    for err in errors:
        sys.stderr.write(f"repo-guard: {err}\n")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
