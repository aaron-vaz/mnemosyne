"""A profile is the part of a review that the user chooses: a persona, context files and the passes.

Profiles, lenses and context files are read only from the skill folder and the private config folder. A private
file adds to the shipped one of the same name or replaces it, and is never read from the reviewed repository.
Shipped files are as trusted as this code, also when the reviewed repository holds the skill.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from . import pipeline
from .harness import Refused

DEFAULT = "self"
_KEYS = ("persona", "context", "passes")
MAX_PROFILE_BYTES = 64 * 1024
MAX_PERSONA_BYTES = 8 * 1024
MAX_FILE_BYTES = 32 * 1024
MAX_CONTEXT_FILES = 8
# a prompt is one argv entry, which Linux caps at 128 KiB: the rest is left for the fixed text
MAX_INJECTED_BYTES = 96 * 1024


@dataclass(frozen=True)
class _Root:
    path: Path
    # realpaths that no file of this root may resolve into; None: the shipped files, which are not checked
    forbidden: tuple | None = None


def _identity(path) -> tuple | None:
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return info.st_dev, info.st_ino


def _inside(path: str, folders) -> bool:
    """By name, which also covers paths that do not exist, and by file identity: a case-insensitive disk or a bind
    mount gives one folder two names."""
    if any(Path(path).is_relative_to(folder) for folder in folders):
        return True
    identities = {_identity(folder) for folder in folders} - {None}
    return any(_identity(part) in identities for part in (Path(path), *Path(path).parents))


def _resolved(folders) -> tuple:
    return tuple(os.path.realpath(folder) for folder in folders)


def _contain(root: _Root, path: Path, real: str) -> None:
    if root.forbidden is None:
        return
    if _inside(real, root.forbidden):
        raise Refused(f"{path} is inside the reviewed repository")
    if not _inside(real, [os.path.realpath(root.path)]):
        raise Refused(f"{path} leads out of {root.path}")


def _read(root: _Root, relative: str, limit: int) -> str:
    path = root.path / relative
    real = os.path.realpath(path)
    _contain(root, path, real)
    try:
        # nonblocking: a FIFO would otherwise wait for a writer
        descriptor = os.open(real, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as source:
            # what was opened, not what the name led to before: a parent folder can be swapped in between
            _contain(root, path, os.readlink(f"/proc/self/fd/{source.fileno()}"))
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise Refused(f"{path} is not a regular file")
            raw = source.read(limit + 1)
        if len(raw) > limit:
            raise Refused(f"{path} is larger than {limit} bytes")
        text = raw.decode("utf-8")
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read {path}: {error}") from error
    if "\0" in text:
        raise Refused(f"{path} holds a NUL byte")
    return text


def _find(private: _Root, shipped: _Root, relative: str) -> _Root | None:
    # lexists: a broken private file is refused, it never falls back to the shipped one
    return next((root for root in (private, shipped) if os.path.lexists(root.path / relative)), None)


def _context_name(value) -> bool:
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    return not value.startswith("/") and ".." not in value.split("/")


def _parse(text: str, name: str) -> dict:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise Refused(f"profile {name}: not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise Refused(f"profile {name}: not a JSON object")
    unknown = sorted(set(data) - set(_KEYS))
    if unknown:
        raise Refused(f"profile {name}: unknown key: {', '.join(unknown)}")
    persona = data.get("persona", "")
    if not isinstance(persona, str) or "\0" in persona:
        raise Refused(f"profile {name}: persona must be text")
    # a lone surrogate survives json.loads and fails at the exec of the pass
    if len(persona.encode("utf-8", "surrogatepass")) > MAX_PERSONA_BYTES or persona.encode(
            "utf-8", "replace").decode("utf-8") != persona:
        raise Refused(f"profile {name}: persona is too long or is not valid text")
    context = data.get("context", [])
    if not isinstance(context, list) or len(context) > MAX_CONTEXT_FILES or not all(map(_context_name, context)):
        raise Refused(f"profile {name}: context must be a list of at most {MAX_CONTEXT_FILES} relative paths "
                      "without ..")
    return data


def apply(plan: pipeline.Pipeline, name: str, skill_dir: Path, config_dir: Path, repo_dirs, checkouts):
    """The plan of this profile. repo_dirs hold the reviewed change; checkouts are all working trees of the
    repository, where the private folder must not lie either."""
    if not pipeline.is_name(name):
        raise Refused(f"not a profile name: {name!r}")
    shipped = _Root(Path(skill_dir))
    private = _Root(Path(config_dir), _resolved([*repo_dirs, *checkouts]))
    # a repository that only holds the folder, such as dotfiles at $HOME, is fine while nothing would be read
    layered = any(os.path.lexists(private.path / folder) for folder in ("profiles", "lenses"))
    if layered and _inside(os.path.realpath(private.path), private.forbidden):
        raise Refused(f"the config folder {private.path} is inside the reviewed repository")

    relative = f"profiles/{name}.json"
    home = _find(private, shipped, relative)
    if home is None and name != DEFAULT:
        raise Refused(f"unknown profile {name}")
    data = {} if home is None else _parse(_read(home, relative, MAX_PROFILE_BYTES), name)

    config = dict(plan.config)
    if "passes" in data:
        config["passes"] = data["passes"]
        pipeline.check_passes(config["passes"])
    persona = data.get("persona", "").strip()
    context = [(path, _read(home, path, MAX_FILE_BYTES)) for path in data.get("context", [])]

    lenses, private_lenses = {}, False
    for pass_name, row in config["passes"].items():
        texts = []
        for lens in row["lenses"]:
            relative = f"lenses/{lens}.md"
            root = _find(private, shipped, relative)
            if root is None:
                raise Refused(f"pipeline: pass {pass_name}: unknown lens {lens}")
            private_lenses = private_lenses or root is private
            texts.append(_read(root, relative, MAX_FILE_BYTES))
        lenses[pass_name] = texts
        injected = [persona, *texts, *(text for _, text in context)]
        if sum(len(text.encode("utf-8")) for text in injected) > MAX_INJECTED_BYTES:
            raise Refused(f"pass {pass_name}: persona, context and lenses are over {MAX_INJECTED_BYTES} bytes")

    material = [persona, context, config["passes"], {pass_name: [list(pair) for pair in zip(
        config["passes"][pass_name]["lenses"], texts)] for pass_name, texts in lenses.items()}]
    digest = hashlib.sha256(json.dumps(material, sort_keys=True).encode("utf-8")).hexdigest()
    return replace(plan, config=config, lenses=lenses, persona=persona, private_lenses=private_lenses,
                   context=[text for _, text in context], profile={"name": name, "sha256": digest})
