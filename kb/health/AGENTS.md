# kb/health

The Mnemosyne health monitor: one data module, three outputs (text and JSON for `kb/mnemosyne status`, a cached one-line notice for the SessionStart hook, a self-contained HTML report). Usage and task steps: [docs/runbooks.md#check-mnemosyne-health](../../docs/runbooks.md#check-mnemosyne-health), [docs/runbooks.md#read-or-reset-the-events-log](../../docs/runbooks.md#read-or-reset-the-events-log).

The package is `kb/health/`, not `kb/mnemosyne/`, because the file `kb/mnemosyne` is the CLI wrapper and cannot share a name with a directory.

## Entry points

| File | Role |
|------|------|
| `kb/mnemosyne` | Wrapper. Runs `python3 -I -B kb/health/cli.py`. `KB_HEALTH_PYTHON` picks the interpreter |
| `kb/health/health.py` | The data: threshold constants, `REASON_TEXT`, the card functions, `collect`, snapshot read and write, `format_line`, `format_text` |
| `kb/health/cli.py` | Subcommands `status` (`--json`, `--check`, `--line`; all but `--line` also write `insights.json`), `snapshot` (`--if-stale`; also writes `insights.json` and `report.html`, best effort, from the snapshot it just wrote), `selftest`, `report` (`--open`; also writes `insights.json`). The report also reads `review-queue.json` (stat first, 512 KiB cap; a missing or bad file gives "not available yet") |
| `kb/health/measures.py` | The extra measures: `collect_measures(ctx)` (merged into the snapshot by `collect`) and `collect_insights` (`insights.json`). Every measure fails soft to an empty form. Reads the events rows, `kb/index.tsv` and kb-learn's `run.log` |
| `kb/health/html.py` | `render(snapshot, insights=None, queue=None)`: the HTML report, nothing else |
| `kb/health/tests/` | `test_health.py`, `test_measures.py`, `test_cli.py`, `test_html.py` |
| `kb/test-mnemosyne.sh` | Runs the test modules once per interpreter, with a before and after check of the real monitor dir |
| `kb/health/sync.py` | `kb/mnemosyne sync [--force] [--dry-run] [--json]`: fast-forwards the clone and the private store, commits and pushes private entry files, merges a diverged private store when the merge is clean and entry-only, rebuilds the keyword index and starts a detached `search-kb.sh --refresh-semantic`. Also the module API health reads: `SYNC_INTERVAL_S`, `sync_dir`, `load_result`, `install_needed`, `enabled`. The wrapper `kb/mnemosyne` dispatches `sync` to it before `cli.py`. Runbook: [docs/runbooks.md#keep-the-kb-in-sync-across-machines](../../docs/runbooks.md#keep-the-kb-in-sync-across-machines) |
| `adapters/claude/hooks/kb-sync-poke.sh` | SessionStart hook (`startup\|resume`): starts `kb/mnemosyne sync` detached, prints nothing. Test: `adapters/claude/tests/kb-sync-poke-mechanical.sh` |
| `adapters/claude/hooks/mnemosyne-poke.sh` | SessionStart hook: prints `status --line`, starts `snapshot --if-stale` detached. Test: `adapters/claude/tests/mnemosyne-poke-mechanical.sh` |

## Traps

- Import rule: put only the `kb` dir on `sys.path`, never `kb/health`. The package holds a module named `health`, so `import health` would resolve to the module. `cli.py` and every test do `from health import health`.
- Python 3.9, standard library only, run under `-I -B` (no bytecode in the clone).

## Files in the monitor dir

- `health.json` keys added to the v1 snapshot (additive, readers tolerate a missing key): `reason_text` (`{code: sentence}` for each reason code present in a card, from `REASON_TEXT`), `usage30`, `kb`, `kb.log_coverage_days` (whole days the events log covers; an int, the only upkeep figure), `reviewer_runs`, `reviewer_repeat_failures` (sessions that failed more than once: cumulative kb-learn failure count of 2 or more, not consecutive) (the last four come from `measures.py`; a failing measure leaves its key out or empty and never breaks `collect`).
- `insights.json` (mode 600, atomic, refused inside the clone, like `health.json`): top queries and top reads for the last 30 days (`DAYS` in `measures.py`) and up to 500 never-surfaced slugs of the last 90 days (`never_surfaced_90d`; there is no 30-day slug list). `review-queue.json` (kb-learn writes it, mode 600, atomic, refused inside the clone; read by the report and the mod) also holds slugs, entry text and transcript quotes, and `review-marks.json` (the health mod writes it) holds proposal ids, hashes and a decision only. `health.json` stays counts, levels and timestamps only: it stays free of slugs, text and quotes. A failure to write it is non-fatal and never changes an exit code.

- The Claude Code mod `mnemosyne-health` (`adapters/claude/mods/health/hooks/data.ts`) also reads `health.json`, `insights.json`, `review-queue.json` and `review-marks.json`. It treats them as untrusted (size caps 64 KiB, 256 KiB, 512 KiB and 64 KiB, version 1, fixed level set) and tolerates missing keys. A schema change to either file updates `data.ts` and its tests in the same commit, and a version bump needs the mod updated.

## Sync state

- Dir: `${XDG_STATE_HOME:-$HOME/.local/state}/mnemosyne/sync/` (mode 700): `sync.lock`, `last-run`, `last-result.json` (600, atomic, codes and counts only), `install-needed` (marker; only `install.sh` removes it), `semantic.lock`. It is not the monitor dir. Format and codes: the runbook.
- The Backups card reads `last-result.json` through `sync.load_result`. Reasons, before the backup reasons: `sync-install-needed` (warn), `sync-diverged` (warn), `sync-failing` (warn at `SYNC_FAIL_WARN` = 3 consecutive failures), `in-progress` (warn: a repo has a merge, cherry-pick, revert, rebase, bisect or unmerged path pending), `sync-stuck` (warn: sync on, last status not `ok`, and the last run's `finished` is more than `SYNC_STUCK_S` = 3 days after `last_ok`; with no `last_ok` it counts from `first_run`; a result with no `finished` never warns, and an idle machine does not warn because the clock is the last run, not now), `sync-never` (neutral: sync off or never ran). Figures: `sync_age_s` (omitted when never run), `repo_behind`, `repo_ahead`, `private_behind`, `private_ahead`, `sync_failures`. The card never fetches.
- Sync writes one `sync` / `run` event (actor `monitor`) per real run, and no event for a throttled, busy, off or dry run.

## Invariants


- No socket and no network call anywhere: the monitor must work offline and cannot leak.
- The snapshot (`health.json`) holds counts, levels, timestamps, fixed reason codes and their fixed sentences only: it is read by the hook and the report, so no slug, query, path, project name or exception text may enter it.
- The HTML has exactly one executable inline script (`report_marks.js`, inlined verbatim) plus one `application/json` block (`marks-data`: `{id, hash, eligible}` rows, ids and hashes checked by regex in `html.py` and again in the script, `<`, `>`, `&`, U+2028 and U+2029 written as `\u` escapes). A `Content-Security-Policy` meta, first in `<head>`, pins the script by `sha256` and sets `default-src 'none'` (no network, no eval, no inline handler). The script only tags proposals: Approve, Reject and Undo (private items with no `leak`, `judge_leak` or `needs_terminal` flag) and Done reviewing write `review-marks.json` through a file the user picks once with `showOpenFilePicker` (Chromium only; the handle is never stored; the name must be exactly `review-marks.json`; every write re-reads and validates the file, checks `lastModified` and size again just before `createWritable` ("changed; press again") and never overwrites a bad one). There is no create button (a save picker truncates an existing file): the report writer creates `review-marks.json` next to `report.html` with `{"version":1,"marks":[]}` when nothing exists at that path (`O_EXCL|O_NOFOLLOW`, mode 600, best effort, never overwrites, never follows a symlink; `cli._create_marks_file`). kb-learn applies the marks. It uses `textContent` only, never `innerHTML`, and the page reads the same with the script blocked. The refresh meta is left out when the page has a markable proposal, because a reload drops the picked file mid-review. No external URL (no `src`, no `http://`, no `url=`; the only `href` is the favicon `data:` URI of the Mnemosyne icon; the one `http://` text is the SVG namespace `http://www.w3.org/2000/svg` inside the inline icon, and the icon is used only when every tag in the asset is `svg`, `rect`, `polyline` or `circle`), every value escaped by `html.esc` (control characters become spaces, bidi, zero-width and tag characters are dropped, field before/after text keeps its newlines; hand-rolled so a script run from kb/health cannot pick up the stdlib `html` module by accident), and the file is mode 600: it opens from disk and must not fetch anything. The `<meta http-equiv="refresh" content="300">` (pages with no markable proposal only) has no URL, so an open tab only re-reads the same file (`REFRESH_SECONDS` in `html.py`).
- The index card never waits for a semantic build: `kb_semantic.py status` prints `busy <seconds>` and exits 0 while a build or a semantic search holds the index lock (`<seconds>` is the time since the holder recorded taking it; plain `busy` when none is recorded), and the card treats that as healthy with no reason code. `semantic-status-failed` comes from a failed or timed-out status call, or from `busy` with more than `sync.SEMANTIC_TIMEOUT_S` seconds (the sync's limit for a refresh, so the holder is stuck).
- Every subprocess uses a fixed argv, no shell, stdin `/dev/null` and a timeout: a stuck tool must not hang the monitor, and no input reaches a shell.
- Each card runs in its own `try`. A failure gives level `bad` with the code `card-error`, never the exception text: one broken check must not hide the others, and text can carry private data.
- Usage figures come only through `kb_events.usage_only`: monitor and hook rows would otherwise count as use.
- `semantic` and `hybrid` search rows count in `searches` but not in hit or miss: their rows carry no hit count.
- `repush` rows (rules pushed again after a compaction) are counted apart and never enter the session or late rates: they would skew the push budgets.
- An optional part that is not set up (no private store, no semantic venv, no reviewer token, no scheduler) is `neutral`, not a problem.
- Thresholds are named constants at the top of `health.py` (`REVIEWER_WARN_HOURS`, `SESSION_PUSH_BUDGET_MS`, `SNAPSHOT_MAX_AGE_S` and so on): change one there, never inline.
- `status --line` reads the cache only and runs no subprocess: it runs in the SessionStart path and must stay fast.
- The monitor dir must stay outside the clone: it holds the events log and the snapshot.

## Add a card

1. Add the id to `CARD_ORDER` and a title to `TITLES` in `health.py`.
2. Write `card_<name>(ctx)` returning `(level, reasons, figures)`. Use only fixed reason codes and integer or fixed-enum figures.
3. Add each new code and its sentence to `REASON_TEXT`.
4. Add the function to the `functions` tuple in `collect`, in the same position as its id in `CARD_ORDER` (they are zipped), so `run_card` wraps it.
5. Add tests in `tests/test_health.py` with fakes.
6. Update the card list in [docs/runbooks.md#check-mnemosyne-health](../../docs/runbooks.md#check-mnemosyne-health).

## Tests

`bash kb/test-mnemosyne.sh` runs the unit tests once for `python3` and once for `/usr/bin/python3` when it differs. The sync tests run in the same script. The hooks have their own mechanical tests, fully isolated: `bash adapters/claude/tests/mnemosyne-poke-mechanical.sh` and `bash adapters/claude/tests/kb-sync-poke-mechanical.sh`. Never run the sync or its hook against a real clone in a test: use a temp `HOME`, `KB_HEALTH_ROOT`, `KB_PRIVATE_DIR` and `file://` bare remotes, and set `MNEMOSYNE_SYNC=off` in any suite that could start the hook.

Tests never touch the real state dir: they set `HOME`, `XDG_STATE_HOME` and `KB_EVENTS_LOG` to a temp dir, and the script checks that the real monitor dir is unchanged. Tools are replaced by fakes through `KB_HEALTH_KB_LEARN` (the `kb-learn` wrapper), `KB_HEALTH_AUDIT` (`audit-kb.sh`), `KB_HEALTH_SESSION_HOOK` (the session hook for the selftest) and `KB_HEALTH_ROOT` (a fake clone with its own `hooks.json` and scripts). `git`, `open` and `xdg-open` are fakes first on `PATH`. The launchd and systemd branches are covered by fake `kb-learn schedule status` output; health.py never calls `launchctl` or `systemctl` itself.
