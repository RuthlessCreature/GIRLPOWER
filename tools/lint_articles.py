from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


_FILENAME_FORBIDDEN = re.compile(r'[<>:"/\\\\|?*]')
_WS = re.compile(r"\s+")


def approx_non_whitespace_chars(text: str) -> int:
    return len(_WS.sub("", text))


def lint_article_markdown(markdown: str, min_chars: int, max_chars: int) -> list[str]:
    issues: list[str] = []
    text = markdown.strip()
    if not text:
        return ["empty file"]

    char_count = approx_non_whitespace_chars(text)
    if char_count < min_chars:
        issues.append(f"too short: {char_count} < {min_chars}")
    if char_count > max_chars:
        issues.append(f"too long: {char_count} > {max_chars}")

    forbidden_phrases = [
        "你应该",
        "你可以",
        "建议你",
        "最好",
        "请你",
        "你需要",
        "你必须",
        "立刻",
        "马上",
        "赶紧",
        "一定要",
        "离婚",
        "分手",
        "报复",
        "对抗",
        "维权",
        "律师",
        "法律建议",
        "心理咨询",
        "心理治疗",
        "抑郁症",
        "药物",
        "所有男人",
        "男人都",
        "所有女人",
        "女人都",
        "永远",
        "绝对",
        "必然",
    ]
    hits = [p for p in forbidden_phrases if p in text]
    if hits:
        issues.append("contains risky phrases: " + ", ".join(hits[:12]) + ("..." if len(hits) > 12 else ""))

    title = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if title and not title.startswith("# "):
        issues.append("missing H1 title (# ...)")

    return issues


def sanitize_filename_component(text: str, max_len: int = 80) -> str:
    cleaned = _FILENAME_FORBIDDEN.sub("＿", text)
    cleaned = _WS.sub(" ", cleaned).strip(" .\t\r\n")
    if not cleaned:
        cleaned = "untitled"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or "untitled"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Lint generated articles in articles/ directory.")
    parser.add_argument("dir", nargs="?", default="articles", type=Path)
    parser.add_argument("--min-chars", type=int, default=1500)
    parser.add_argument("--max-chars", type=int, default=3000)
    parser.add_argument("--json", action="store_true", help="Emit JSON lines.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any issues.")
    args = parser.parse_args(argv)

    if not args.dir.exists():
        print(f"Directory not found: {args.dir}", file=sys.stderr)
        return 2

    md_files = sorted([p for p in args.dir.rglob("*.md") if p.is_file()])
    problems = 0
    for path in md_files:
        if path.name == "manifest.jsonl":
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        issues = lint_article_markdown(content, min_chars=args.min_chars, max_chars=args.max_chars)
        if issues:
            problems += 1
            if args.json:
                row = {"path": str(path), "issues": issues}
                print(json.dumps(row, ensure_ascii=False))
            else:
                print(f"{path}: {issues}", file=sys.stderr)

    if problems:
        msg = f"Found issues in {problems}/{len(md_files)} files"
        if args.strict:
            print(msg, file=sys.stderr)
            return 1
        print(msg, file=sys.stderr)
    else:
        print(f"OK ({len(md_files)} files checked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

