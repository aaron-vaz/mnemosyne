#!/usr/bin/env python3
"""Write <out>/agents-skills/<name> and <out>/skills-report.txt.

This repo's own skills are linked from the clone by install.sh, so they are only counted here:
for name collisions and for the description budget.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codexlib
from codexlib import CodexError

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MIN_CAP, MAX_CAP = 80, 240
ACTIONS = ("ship", "skip", "required")

# rank 0: never shortened. link: resolved dir to link to. text: SKILL.md to write. Neither: counted, not emitted.
Skill = namedtuple("Skill", "name description source rank link text", defaults=(0, None, None))


class Report:
    def __init__(self):
        self.excluded, self.plugins, self.collisions = [], [], []

    def warn(self, message):
        print(f"build-skills: WARNING {message}", file=sys.stderr)

    def exclude(self, what, why):
        self.excluded.append((what, why))
        self.warn(f"{what}: {why}; skipped")


class Names:
    """First claim wins. Case is folded because the default macOS filesystem folds it."""

    def __init__(self, report):
        self.owners, self.report = {}, report

    def claim(self, skill, *aliases):
        keys = {n.lower() for n in (skill.name, *aliases)}
        taken = sorted(k for k in keys if k in self.owners)
        if taken:
            self.report.collisions.append(f"{taken[0]}: kept {self.owners[taken[0]]}; dropped {skill.source}")
            return False
        self.owners.update(dict.fromkeys(keys, skill.source))
        return True


def one_line(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def read_skill(directory):
    """(name, description), or ValueError with the reason."""
    md = directory / "SKILL.md"
    if not md.is_file():
        raise ValueError("no SKILL.md")
    meta, _ = codexlib.split_frontmatter(md.read_text(encoding="utf-8-sig", errors="replace"))
    if meta is None:
        raise ValueError("no frontmatter")
    name, description = one_line(meta.get("name")), one_line(meta.get("description"))
    if not name or not description:
        raise ValueError("frontmatter lacks name or description")
    if not NAME_RE.match(name):
        raise ValueError(f"unsafe name {name!r}")
    return name, description


def listed(directory):
    if not directory.is_dir():
        return []
    return [p for p in sorted(directory.iterdir())
            if not (p.name.startswith(".") or p.name.endswith(".bak") or p.name == "__pycache__")]


def git(root, *args):
    # A hook exports GIT_DIR, which would outrank -C.
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def repo_skill_dirs(root):
    """The same set as own_skills in install.sh: tracked skills in a git clone, else every real directory."""
    top = git(root, "rev-parse", "--show-toplevel")
    if top and Path(top.rstrip("\n")).resolve() == root:
        tracked = git(root, "ls-files", "-z", "--", ":(glob)skills/*/SKILL.md")
        if tracked is None:
            raise CodexError(f"{root}: git ls-files failed")
        found = [root / path for path in tracked.split("\0") if path]
        return [md.parent for md in sorted(found) if md.is_file()]
    return [d for d in sorted((root / "skills").glob("*")) if (d / "SKILL.md").is_file() and not d.is_symlink()]


def repo_skills(root, excluded, names, report):
    skills = []
    for directory in repo_skill_dirs(root):
        entry = f"skills/{directory.name}"
        if entry in excluded:
            report.excluded.append((entry, "repo skill excluded by an overlay"))
            continue
        try:
            name, description = read_skill(directory)
        except ValueError as error:
            report.warn(f"repo {entry}: {error}")
            name, description = directory.name, ""
        skill = Skill(name, description, f"repo {entry}")
        if names.claim(skill, directory.name):
            skills.append(skill)
    return skills


def overlay_skills(home, names, report):
    installed = (home / ".agents/skills").resolve()
    skills = []
    # The first overlay in name order wins, as in adapters/claude/link-items.sh.
    for overlay in codexlib.overlays(home):
        for directory in listed(overlay / "skills"):
            label = f"overlay {overlay.name} skills/{directory.name}"
            if directory.is_symlink() and not directory.exists():
                report.exclude(label, "dangling symlink")
                continue
            if not directory.is_dir():
                continue
            try:
                name, description = read_skill(directory)
            except ValueError as error:
                report.exclude(label, str(error))
                continue
            real = directory.resolve()
            skill = Skill(name, description, label, link=real)
            if real.parent == installed:
                report.excluded.append((label, "already installed in the Codex user skills dir"))
                skill = skill._replace(link=None)
            if names.claim(skill, directory.name):
                skills.append(skill)
            else:
                report.warn(f"{label}: the name is taken; skipped")
    return skills


def lang_descriptions(root, home):
    paths = [root / "adapters/codex/skills/lang.tsv"]
    paths += [o / "adapters/codex/lang.tsv" for o in codexlib.overlays(home)]
    if not paths[0].is_file():
        raise CodexError(f"{paths[0]}: missing")
    return {row[0]: row[1] for path in paths if path.is_file() for row in codexlib.read_rows(path, 2)}


def rule_files(root, home, excluded, report):
    """{file name: (path, label)}: a repo rule beats an overlay rule, an earlier overlay beats a later one."""
    sources = [(root / "adapters/claude/rules", "", excluded)]
    sources += [(o / "adapters/claude/rules", f"overlay {o.name} ", set())
                for o in codexlib.overlays(home)]
    rules = {}
    for directory, prefix, skipped in sources:
        for path in listed(directory):
            label = f"{prefix}rule {path.name}"
            if path.suffix != ".md" or f"rules/{path.name}" in skipped:
                continue
            # Checked before the name is taken, so a dead link hides no other rule.
            if not path.is_file():
                report.exclude(label, "dangling symlink")
            elif path.name in rules:
                report.collisions.append(f"rules/{path.name}: kept {rules[path.name][1]}; dropped {label}")
                report.warn(f"{label}: the name is taken; skipped")
            else:
                rules[path.name] = (path, label)
    return rules


def skill_md(name, description, body):
    quoted = json.dumps(description, ensure_ascii=False)
    return f"---\nname: {name}\ndescription: {quoted}\n---\n\n{body.strip()}\n"


def lang_skills(root, home, excluded, names, report):
    descriptions = lang_descriptions(root, home)
    skills = []
    for filename, (path, label) in sorted(rule_files(root, home, excluded, report).items()):
        meta, body = codexlib.split_frontmatter(path.read_text(encoding="utf-8-sig"))
        globs = (meta or {}).get("paths")
        if not globs:
            continue
        name = f"lang-{path.stem}"
        if not NAME_RE.match(name):
            report.exclude(label, f"unsafe name {name!r}")
            continue
        globs = ", ".join(globs) if isinstance(globs, list) else one_line(globs)
        description = descriptions.get(filename) or (
            f"Use when reading, writing, editing or reviewing files that match {globs}. Invoke before touching one.")
        skill = Skill(name, description, label, text=skill_md(name, description, body))
        if names.claim(skill):
            skills.append(skill)
    return skills


def policy_rows(path):
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        cells = [cell.strip() for cell in line.split("|")]
        where = f"{path}:{number}"
        if len(cells) not in (4, 5):
            raise CodexError(f"{where}: expected 4 or 5 columns, got {len(cells)}")
        plugin, action, rank, reason = cells[:4]
        if action not in ACTIONS:
            raise CodexError(f"{where}: action must be one of {', '.join(ACTIONS)}")
        if action != "skip" and not (rank.isdecimal() and int(rank) > 0):
            raise CodexError(f"{where}: rank must be a number from 1")
        if len(cells) == 5 and action != "required":
            raise CodexError(f"{where}: only a required row takes a skill list")
        subset = {s.strip() for s in cells[4].split(",") if s.strip()} if len(cells) == 5 else set()
        yield plugin, (action, int(rank) if action != "skip" else 0, reason, subset)


def plugin_policy(root, home):
    base = root / "adapters/codex/skills/plugins.policy"
    if not base.is_file():
        raise CodexError(f"{base}: missing")
    paths = [base] + [o / "adapters/codex/plugins.policy" for o in codexlib.overlays(home)]
    return {plugin: row for path in paths if path.is_file() for plugin, row in policy_rows(path)}


def installed_plugins(path, report):
    try:
        plugins = json.loads(path.read_text(encoding="utf-8"))["plugins"]
        if not isinstance(plugins, dict):
            raise ValueError("plugins is not an object")
    except (OSError, ValueError, KeyError, TypeError) as error:
        report.warn(f"{path}: unreadable plugin data ({error!r}); plugin skills skipped")
        return None
    return plugins


def install_dir(installs):
    for install in installs if isinstance(installs, list) else []:
        value = install.get("installPath") if isinstance(install, dict) else None
        # An empty path would mean the current directory.
        if isinstance(value, str) and os.path.isabs(value) and (Path(value) / "skills").is_dir():
            return Path(value).resolve()
    return None


def one_plugin(key, directory, row, names, report):
    _, rank, _, subset = row
    skills, found = [], set()
    for entry in listed(directory / "skills"):
        if not entry.is_dir() or not (entry / "SKILL.md").is_file() or (subset and entry.name not in subset):
            continue
        found.add(entry.name)
        try:
            name, description = read_skill(entry)
        except ValueError as error:
            report.exclude(f"plugin {key} skills/{entry.name}", str(error))
            continue
        skill = Skill(name, description, f"plugin {key}", rank, link=entry.resolve())
        if names.claim(skill):
            skills.append(skill)
    for missing in sorted(subset - found):
        report.warn(f"plugin {key} has no skill {missing}")
    return skills


def plugin_skills(root, home, names, report):
    policy = plugin_policy(root, home)
    data = home / ".claude/plugins/installed_plugins.json"
    if not data.exists():
        report.plugins.append(("-", "skip", "no Claude plugin data on this machine"))
        return []
    installed = installed_plugins(data, report)
    if installed is None:
        return []
    enabled = codexlib.merged_settings(root, home).get("enabledPlugins") or {}
    if not isinstance(enabled, dict):
        report.warn("enabledPlugins in the Claude settings is not an object")
        enabled = {}

    required = {plugin for plugin, row in policy.items() if row[0] == "required"}
    for plugin in sorted(required - {key.split("@")[0] for key in installed}):
        report.warn(f"required plugin {plugin} is not installed")
        report.plugins.append((plugin, "skip", "required but not installed"))

    wanted = []
    for key in sorted(set(enabled) | {k for k in installed if k.split("@")[0] in required}):
        plugin = key.split("@")[0]
        row = policy.get(plugin)
        if not enabled.get(key) and plugin not in required:
            report.plugins.append((key, "disabled", "not enabled"))
        elif row is None:
            report.warn(f"plugin {plugin} is enabled but has no row in plugins.policy; skipped")
            report.plugins.append((key, "skip", "unclassified"))
        elif row[0] == "skip":
            report.plugins.append((key, "skip", row[2]))
        elif (directory := install_dir(installed.get(key))) is None:
            report.warn(f"plugin {key} has no installed skills directory; skipped")
            report.plugins.append((key, "skip", "install path or skills/ missing"))
        else:
            wanted.append((row[1], key, directory, row))

    skills = []
    for _, key, directory, row in sorted(wanted, key=lambda w: w[:2]):
        found = one_plugin(key, directory, row, names, report)
        report.plugins.append((key, row[0], f"{len(found)} skills; {row[2]}"))
        skills += found
    return skills


def size(skills):
    return sum(len(s.name) + len(s.description) for s in skills)


def shortened(description, cap):
    if len(description) <= cap:
        return description
    return description[:cap - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "\N{HORIZONTAL ELLIPSIS}"


def compacted_md(skill, description):
    """The skill's SKILL.md with the short description, and the full one moved into the body."""
    lines = (skill.link / "SKILL.md").read_text(encoding="utf-8-sig", errors="replace").split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    head, skipping = [], False
    for line in lines[1:end]:
        line = line.rstrip("\r")
        if re.match(r"description\s*:", line):
            head.append(f"description: {json.dumps(description, ensure_ascii=False)}")
            skipping = True
        elif not (skipping and (not line.strip() or line.startswith((" ", "\t", "- ")))):
            head.append(line)
            skipping = False
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return "\n".join(["---", *head, "---", "", f"Original invocation guidance: {skill.description}", "", body])


def fit(skills, budget, report):
    """Shorten plugin descriptions until all of them fit; no skill is ever dropped."""
    if size(skills) <= budget * 4:
        return skills
    plugins = [s for s in skills if s.rank]
    if not plugins:
        report.warn(f"skill descriptions exceed the budget of {budget} tokens and no plugin skill can be shortened")
        return skills
    fixed = size([s for s in skills if not s.rank])
    cap = min(MAX_CAP, (budget * 4 - fixed - sum(len(s.name) for s in plugins)) // len(plugins))
    if cap < MIN_CAP:
        raise CodexError(f"description budget {budget} cannot retain all skills with usable triggers; no skills shed")

    def apply(skill):
        short = shortened(skill.description, cap)
        if not skill.rank or short == skill.description:
            return skill
        return skill._replace(description=short, text=compacted_md(skill, short))

    return [apply(s) for s in skills]


def clear(target):
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)


def emit(target, skill):
    entry = target / skill.name
    if skill.text is None:
        entry.symlink_to(skill.link)
        return
    entry.mkdir()
    codexlib.write_text(entry / "SKILL.md", skill.text)
    for asset in sorted(skill.link.iterdir()) if skill.link else []:
        if asset.name != "SKILL.md":
            (entry / asset.name).symlink_to(asset)


def render_report(skills, report, before, budget):
    emitted = [s for s in skills if s.link or s.text]
    lines = [
        f"skills-report ({len(emitted)} emitted, {len(skills) - len(emitted)} counted only, "
        f"{len(report.excluded)} excluded, 0 shed)",
        "",
        f"budget: chars_before_compaction={before} est_tokens_before_compaction={math.ceil(before / 4)} "
        f"chars={size(skills)} est_tokens={math.ceil(size(skills) / 4)} threshold={budget}",
    ]
    for title, keep in (("emitted", True), ("counted only", False)):
        lines += ["", f"== {title} =="]
        lines += [f"{s.name}\trank={s.rank}\t{s.source}\t{len(s.name) + len(s.description)}ch"
                  for s in sorted(skills, key=lambda s: s.name) if bool(s.link or s.text) == keep]
    lines += ["", "== excluded =="] + [f"{what}\t{why}" for what, why in sorted(report.excluded)]
    lines += ["", "== plugins =="] + ["\t".join(row) for row in report.plugins]
    lines += ["", "== collisions =="] + sorted(report.collisions)
    return "\n".join(lines) + "\n"


def build(root, home, out):
    value = os.environ.get("SKILLS_BUDGET_TOKENS", "10000")
    if not value.isdecimal():
        raise CodexError(f"SKILLS_BUDGET_TOKENS must be a number, got {value!r}")
    budget = int(value)

    report = Report()
    names = Names(report)
    excluded = codexlib.excludes(home)
    # Order is rank: the first claim on a name wins.
    skills = repo_skills(root, excluded, names, report)
    skills += overlay_skills(home, names, report)
    skills += lang_skills(root, home, excluded, names, report)
    skills += plugin_skills(root, home, names, report)
    before = size(skills)
    skills = fit(skills, budget, report)

    target = out / "agents-skills"
    clear(target)
    target.mkdir(parents=True)
    for skill in skills:
        if skill.link or skill.text:
            emit(target, skill)
    codexlib.write_text(out / "skills-report.txt", render_report(skills, report, before, budget))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--home", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        build(Path(args.root).resolve(), Path(args.home), Path(args.out))
    except (CodexError, OSError, UnicodeDecodeError) as error:
        sys.exit("build-skills: " + one_line(str(error)))


if __name__ == "__main__":
    main()
