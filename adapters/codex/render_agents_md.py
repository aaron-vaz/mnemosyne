"""Renders AGENTS.md: preamble, global instructions, always-on rules and the delegation note."""
import argparse
import os
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codexlib
from codexlib import CodexError


def read(path):
    return path.read_text(encoding="utf-8").strip("\n")


def with_overlays(root, overlays, relative):
    """The repo file, then each overlay's file of the same relative path."""
    return [read(root / relative)] + [read(o / relative) for o in overlays if (o / relative).is_file()]


def always_on(path):
    """The rule body without frontmatter, or None for a rule scoped by "paths:"."""
    meta, body = codexlib.split_frontmatter(path.read_text(encoding="utf-8"))
    if meta is not None and "paths" in meta:
        return None
    return body.strip("\n")


def rule_files(root, home):
    repo = {p.name: p for p in (root / "adapters/claude/rules").glob("*.md")}
    added = {}
    for overlay in codexlib.overlays(home):
        for path in (overlay / "adapters/claude/rules").glob("*.md"):
            if path.name in repo:
                print(f"build-agents-md: WARNING {path} ignored: the repo has a rule of that name", file=sys.stderr)
                continue
            added[path.name] = path
    excluded = codexlib.excludes(home)
    ordered = [repo[n] for n in sorted(repo)] + [added[n] for n in sorted(added)]
    return [p for p in ordered if f"rules/{p.name}" not in excluded]


def render(root, home):
    overlays = codexlib.overlays(home)
    parts = with_overlays(root, overlays, "adapters/codex/preamble.md")
    parts += [read(root / "global/AGENTS.md"), read(root / "global/persona.md")]
    parts += [read(o / "global/AGENTS.md") for o in overlays if (o / "global/AGENTS.md").is_file()]
    for path in rule_files(root, home):
        body = always_on(path)
        if body is not None:
            parts.append(f"## Inlined rule: {path.name}\n\n{body}")
    parts += with_overlays(root, overlays, "adapters/codex/delegation-note.md")
    return "\n\n".join(parts) + "\n"


def check_size(text, limit):
    size = len(text.encode("utf-8"))
    if size > limit:
        raise CodexError(f"AGENTS.md is {size} B, over project_doc_max_bytes {limit}")
    if size * 10 > limit * 9:
        print(f"build-agents-md: WARNING AGENTS.md is {size} B, over 90% of project_doc_max_bytes {limit}",
              file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--root", "--home", "--out"):
        parser.add_argument(name, required=True)
    args = parser.parse_args()
    try:
        out = Path(os.path.abspath(args.out))
        with open(out / "config.toml", "rb") as handle:
            limit = tomllib.load(handle)["project_doc_max_bytes"]
        text = render(Path(os.path.realpath(args.root)), Path(os.path.abspath(args.home)))
        check_size(text, limit)
        codexlib.write_text(out / "AGENTS.md", text)
    except (CodexError, OSError, KeyError, ValueError) as error:
        sys.exit(f"build-agents-md: {error}")


if __name__ == "__main__":
    main()
