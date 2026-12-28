#!/usr/bin/python3 -B
"""Reviews the local diff in sandboxed passes and writes findings.json and report.md.

Exit codes: 0 complete, 3 incomplete or failed, 2 refused.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from prreview import confinedrun, gitsnap, harness, pipeline, prepare, profiles, prompts, record  # noqa: E402
from prreview import report, results, sanitise  # noqa: E402
from prreview import settings as configuration  # noqa: E402
from prreview.harness import PassSpec, Refused  # noqa: E402

SKILL_DIR = SCRIPTS.parent
OUTPUTS = record.OUTPUTS
# only git/ is needed past the passes, by the line check of the merge
SCRATCH = ("git", "passes", "s", "canary")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="review.py", description="Sandboxed multi-pass review of the local diff.")
    parser.add_argument("command", nargs="?", choices=["canary"], help="only run the sandbox and isolation check")
    parser.add_argument("--repo", default=".", help="the repository (default: the current folder)")
    parser.add_argument("--base", help="base ref (default: the default branch of origin)")
    parser.add_argument("--profile", help="persona, context and passes of the review (default: self)")
    parser.add_argument("--model", help="model for every pass")
    parser.add_argument("--out", help="also write findings.json and report.md here")
    return parser.parse_args(argv)


def _say(message: str, hidden: list[str]) -> None:
    print("pr-review: " + sanitise.clean(str(message), hidden), file=sys.stderr, flush=True)


def _load_canary():
    try:
        from prreview import canary
    except ImportError as error:
        raise Refused(f"no canary, no run: {error}") from error
    return canary.ensure


def _check_out(out: str, real: gitsnap.RealRepo) -> Path:
    folder = Path(os.path.realpath(out))
    if any(folder.is_relative_to(os.path.realpath(path)) for path in (real.git_dir, real.common_dir)):
        raise Refused(f"--out is inside the git directory: {folder}")
    existing = next(path for path in (folder, *folder.parents) if os.path.lexists(path))
    if not existing.is_dir() or not os.access(existing, os.W_OK | os.X_OK):
        raise Refused(f"--out: {existing} is not a writable folder")
    for name in OUTPUTS:
        target = folder / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise Refused(f"--out: {target} is a link or not a file")
        if not folder.is_relative_to(real.top):
            continue
        ignored = gitsnap.run_git(
            ["check-ignore", "-q", "--", str(target)], gitsnap.base_env(), real.top, check=False
        )
        if ignored.returncode != 0:
            raise Refused(f"--out is inside the repository and git does not ignore {target}")
    return folder


def _write(folder: Path, name: str, text: str) -> None:
    """A new file that replaces the target: a link at the target is never written through."""
    temporary = folder / f".{name}.{secrets.token_hex(8)}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", errors="replace") as target:
            target.write(text)
        os.replace(temporary, folder / name)
    finally:
        temporary.unlink(missing_ok=True)


def _write_all(folder: Path, outputs: dict[str, str]) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in outputs.items():
        _write(folder, name, text)


def _clean_up(run_dir: Path | None) -> None:
    if run_dir is None:
        return
    # a folder without a result has nothing to keep: do not leave it to the next run
    if not record.has_report(run_dir):
        shutil.rmtree(run_dir, ignore_errors=True)
        return
    for name in SCRATCH:
        shutil.rmtree(run_dir / name, ignore_errors=True)


def _slots(plan, settings, hidden: list[str]) -> record.Slots:
    limit = settings.max_parallel or plan.config["max_parallel"]
    message = f"waiting for a free pass slot (max_parallel {limit}, shared by all runs)"
    return record.Slots(settings.state_dir, limit, lambda: _say(message, hidden))


def _canary(check, adapter, pin, settings, config, token, run_dir: Path, model: str, upstream, force: bool,
            slots: record.Slots) -> dict:
    folder = run_dir / "canary"
    folder.mkdir(mode=0o700)
    return check(adapter, pin, settings, config, token, folder, model=model, upstream=upstream, force=force,
                 slot=slots.hold)


def _run_passes(adapter, pin, plan, prepared: dict, run_dir: Path, settings, model, token: str, upstream,
                costs: dict, slots: record.Slots) -> tuple[list, dict, dict, list, list[str]]:
    """Returns (pass specs, raw results by name, markers, refused proxy requests, secrets to redact)."""
    ro_dirs = [Path(prepared[key]) for key in ("tree_dir", "inputs_dir", "base_docs_dir")]
    specs, markers = [], {}
    for name in plan.config["passes"]:
        chosen = pipeline.options(plan.config, name, settings, model)
        dirs = confinedrun.make_pass_dirs(run_dir, name)
        markers[name] = secrets.token_hex(16)
        prompt = prompts.render(name, plan.lenses[name], prepared, markers[name], plan.persona, plan.context,
                                plan.private_lenses)
        specs.append(PassSpec(
            name=name, prompt=prompt, model=chosen.model,
            budget_usd=chosen.budget_usd, timeout_s=chosen.timeout_s, cwd=dirs.work, add_dirs=ro_dirs,
            home=dirs.home, tmp=dirs.tmp,
        ))

    raw: dict[str, dict] = {}
    options = {} if upstream is None else {"upstream": upstream}
    with confinedrun.ProxyPool(token, run_dir, [spec.model for spec in specs], **options) as pool:
        hidden = [token] + [pool.for_model(spec.model).nonce for spec in specs]

        def work(spec: PassSpec) -> None:
            started_at = time.monotonic()
            try:
                with slots.hold():
                    # the wait is not part of the pass: its timeout and duration start here
                    started_at = time.monotonic()
                    result = confinedrun.run_pass(adapter, pin, spec, ro_dirs, run_dir, pool.for_model(spec.model))
            # one broken pass must not discard the others, which are paid for
            except Exception as error:
                result = {"status": "failed", "reason": f"{type(error).__name__}: {error}", "text": "",
                          "cost_usd": None, "duration_s": round(time.monotonic() - started_at, 3)}
            costs[spec.name] = result["cost_usd"]
            raw[spec.name] = result

        # daemon threads, not an executor: an interrupted run must not wait for them at exit
        threads = [threading.Thread(target=work, args=(spec,), daemon=True) for spec in specs]
        costs.update(dict.fromkeys(spec.name for spec in specs))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    refused = [[entry["model"], entry["status"], entry["reason"]] for entry in pool.refused]
    return specs, raw, markers, refused, hidden


def _pass_result(spec: PassSpec, raw: dict | None, marker: str, line_text) -> dict:
    out = {"name": spec.name, "status": "failed", "reason": "no result", "model": spec.model, "cost_usd": None,
           "duration_s": None, "parsed": None}
    if raw is None:
        return out
    out.update({key: raw[key] for key in ("status", "reason", "cost_usd", "duration_s")})
    if out["status"] != "ok":
        return out
    try:
        out["parsed"] = results.parse_output(raw["text"], marker, spec.name, line_text)
    except results.Unparsable as error:
        out.update(status="unparsable", reason=error.reason)
    return out


def _review(plan, args, settings, token: str, adapter, pin, check, upstream, real, out: Path | None,
            run_dir: Path, rec: record.Record, hidden: list[str]) -> int:
    slots = _slots(plan, settings, hidden)
    prepared = prepare.prepare(real.top, args.base, run_dir, plan.config, plan.prescan_rules)

    main_model = pipeline.options(plan.config, "main", settings, args.model).model
    rec.costs["canary"] = None
    canary = _canary(check, adapter, pin, settings, plan.config, token, run_dir, main_model, upstream, False, slots)
    rec.costs["canary"] = 0.0 if canary["cached"] else canary["cost_usd"]
    if not canary["ok"]:
        raise Refused("the canary failed: " + "; ".join(canary["reasons"]))

    specs, raw, markers, refused, used = _run_passes(
        adapter, pin, plan, prepared, run_dir, settings, args.model, token, upstream, rec.costs,
        slots,
    )
    hidden.extend(used)
    line_text = prepare.line_lookup(prepared)
    passes = [_pass_result(spec, raw.get(spec.name), markers[spec.name], line_text) for spec in specs]
    review = sanitise.clean(results.merge(passes, prepared, plan.config, line_text, refused), hidden)
    # our own name and digest, set after the sanitiser so that no redaction rule can change them
    review["profile"] = plan.profile

    outputs = dict(zip(OUTPUTS, (json.dumps(review, indent=1) + "\n", report.render(review))))
    _write_all(run_dir, outputs)
    printed, out_problem = run_dir, ""
    if out:
        # the report is paid for: a failed copy must not hide the one in the run folder
        try:
            _write_all(out, outputs)
            printed = out
        except OSError as error:
            out_problem = f"--out was not written: {type(error).__name__}: {error}"
            _say(out_problem, hidden)

    unfinished = [f"{entry['name']} {entry['status']}" for entry in review["passes"] if entry["status"] != "ok"]
    reasons = ["unfinished passes: " + ", ".join(unfinished)] if unfinished else []
    if out_problem:
        reasons.append(sanitise.clean(out_problem, hidden))
    rec.end(review["state"], "; ".join(reasons) or "ok")
    print(printed / "report.md", flush=True)
    return 0 if review["state"] == "complete" and not out_problem else 3


def _canary_only(plan, args, settings, token: str, adapter, pin, check, upstream, hidden: list[str]) -> int:
    model = pipeline.options(plan.config, "main", settings, args.model).model
    run_dir, lock = record.make_run_dir(settings.runs_root, record.new_run_id(), plan.keep_runs)
    try:
        result = _canary(check, adapter, pin, settings, plan.config, token, run_dir, model, upstream, True,
                         _slots(plan, settings, hidden))
    finally:
        _clean_up(run_dir)
        os.close(lock)
    if not result["ok"]:
        _say("the canary failed: " + "; ".join(result["reasons"]), hidden)
        return 2
    cost = "unknown" if result["cost_usd"] is None else f"{result['cost_usd']:.2f} USD"
    print(f"canary passed, cost {cost}")
    return 0


def run(argv: list[str] | None = None, *, adapter=None, upstream: str | None = None, canary=None,
        env=None, home: Path | None = None, skill_dir: Path = SKILL_DIR) -> int:
    """The keyword arguments are for tests: no flag, variable or setting reaches them.

    A signal during a review ends the process, with 128 + its number.
    """
    args = _parse(argv)
    hidden: list[str] = []
    try:
        confinedrun.preflight()
        plan = pipeline.load(skill_dir)
        # the private layer is checked before the config is read: claude_bin from it is executed
        real = None
        if args.command != "canary":
            real = gitsnap.open_repo(Path(args.repo))
            plan = profiles.apply(
                plan, profiles.DEFAULT if args.profile is None else args.profile, skill_dir,
                (home or Path.home()) / configuration.CONFIG_DIR, (real.top, real.git_dir, real.common_dir),
                real.checkouts(),
            )
        elif args.profile is not None:
            raise Refused("canary takes no --profile")
        settings = configuration.load(os.environ if env is None else env, home or Path.home())
        token = configuration.load_token(settings)
        hidden.append(token)
        adapter = adapter or harness.load()
        pin = adapter.pin(settings)
        check = canary or _load_canary()
        if args.command == "canary":
            return _canary_only(plan, args, settings, token, adapter, pin, check, upstream, hidden)

        out = _check_out(args.out, real) if args.out else None
        key = record.repo_key(real.top)
        repo_lock = record.lock_repo(settings.state_dir, key)
    # nothing is recorded yet, and an unforeseen error must not show a secret in a traceback
    except Exception as error:
        _say(f"refused: {error}", hidden)
        return 2

    run_dir = run_lock = None
    rec = record.Record(settings.state_dir, key, record.new_run_id())

    def interrupted(number: int) -> None:
        # no exception and no return: one would wait for the passes. Their sandboxes die with this process.
        try:
            rec.end("interrupted", f"signal {signal.Signals(number).name}")
            _clean_up(run_dir)
        finally:
            os._exit(128 + number)

    def refuse(state: str, message: str, code: int) -> int:
        rec.end(state, sanitise.clean(message, hidden))
        _say(f"{state}: {message}", hidden)
        return code

    try:
        with record.on_signals(interrupted):
            try:
                record.close_lost(settings.state_dir, key)
                rec.start()
                run_dir, run_lock = record.make_run_dir(settings.runs_root, rec.run_id, plan.keep_runs)
                return _review(plan, args, settings, token, adapter, pin, check, upstream, real, out, run_dir, rec,
                               hidden)
            except Refused as error:
                return refuse("refused", error.reason, 2)
            except prepare.NothingToReview as error:
                return refuse("nothing to review", error.reason, 2)
            except KeyboardInterrupt:
                return refuse("interrupted", "KeyboardInterrupt", 130)
            except Exception as error:
                return refuse("error", f"{type(error).__name__}: {error}", 3)
            finally:
                rec.end("error", "the run ended without a result")
                _clean_up(run_dir)
    finally:
        for descriptor in (run_lock, repo_lock):
            if descriptor is not None:
                os.close(descriptor)


if __name__ == "__main__":
    sys.exit(run())
