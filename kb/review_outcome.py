"""`kb/mnemosyne outcome`: record what happened to code review findings, as counts only. Python 3.9, stdlib only."""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import kb_events  # noqa: E402
import kbentry  # noqa: E402

LABELS = ("blocking", "note")
OUTCOMES = ("fixed", "rejected", "left")
KINDS = tuple((label, outcome) for label in LABELS for outcome in OUTCOMES)
_COUNT = re.compile(r"[0-9]{1,6}")


def _count(text):
    if not _COUNT.fullmatch(text):
        raise argparse.ArgumentTypeError("not a count from 0 to 999999: %r" % text)
    return int(text)


def _days(text):
    days = _count(text)
    if not 1 <= days <= 36500:
        raise argparse.ArgumentTypeError("not a number of days from 1 to 36500: %r" % text)
    return days


def _parser():
    parser = argparse.ArgumentParser(
        prog="mnemosyne outcome", allow_abbrev=False,
        description="Record review finding outcomes: fixed = changed because of the finding, "
                    "rejected = the finding was wrong, left = not acted on.")
    for label, outcome in KINDS:
        parser.add_argument("--%s-%s" % (label, outcome), type=_count, metavar="N")
    parser.add_argument("--project", help="default: the main git checkout name (--stats: all projects)")
    parser.add_argument("--stats", action="store_true", help="print the recorded outcomes")
    parser.add_argument("--days", type=_days, metavar="N", help="with --stats: only the last N days")
    return parser


def record(counts, project):
    if os.environ.get("KB_EVENTS") == "off":
        print("outcome: nothing recorded (KB_EVENTS=off)")
        return 0
    written = 0
    for kind, n in counts:
        # actor monitor keeps these rows out of the usage figures (kb_events.usage_only).
        if not kb_events.record("review", kind, "ok", n=n, project=project, actor="monitor"):
            print("outcome: %d of %d rows recorded; cannot write %s"
                  % (written, len(counts), kb_events.log_path()), file=sys.stderr)
            return 1
        written += 1
    print("outcome: recorded %s for %s" % (", ".join("%s=%d" % item for item in counts), project))
    return 0


def stats(days, project):
    totals = dict.fromkeys(("%s-%s" % kind for kind in KINDS), 0)
    for row in kb_events.read_events(days=days)[0]:
        if row["event"] != "review" or row["status"] != "ok" or row["kind"] not in totals:
            continue
        if project is None or row["project"] == project:
            totals[row["kind"]] += row["n"]
    print("%-8s %6s %8s %6s %8s" % (("label",) + OUTCOMES + ("accuracy",)))
    for label in LABELS:
        fixed, rejected, left = (totals["%s-%s" % (label, outcome)] for outcome in OUTCOMES)
        judged = fixed + rejected
        accuracy = "%.0f%%" % (100.0 * fixed / judged) if judged else "n/a"
        print("%-8s %6d %8d %6d %8s" % (label, fixed, rejected, left, accuracy))
    return 0


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    given = [("%s-%s" % kind, getattr(args, "%s_%s" % kind)) for kind in KINDS]
    if args.stats:
        if any(n is not None for _kind, n in given):
            parser.error("--stats takes no counts")
        return stats(args.days, args.project)
    if args.days is not None:
        parser.error("--days needs --stats")
    counts = [(kind, n) for kind, n in given if n]
    if not counts:
        parser.error("no counts: give at least one count above 0")
    return record(counts, args.project or kbentry.resolve_project(os.getcwd()))


if __name__ == "__main__":
    sys.exit(main())
