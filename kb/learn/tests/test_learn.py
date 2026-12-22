"""Unit tests for kb/learn. Run: python3 -I kb/learn/tests/test_learn.py"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import sqlite3  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import cli  # noqa: E402
import curate  # noqa: E402
import index as idx  # noqa: E402
import marks  # noqa: E402
import normalize  # noqa: E402
import review  # noqa: E402
import review_queue  # noqa: E402
import signals  # noqa: E402
from readers import claude  # noqa: E402

SESSION = "aaaa1111-0000-4000-8000-000000000001"


def record(kind, content, **extra):
    rec = {"type": kind, "sessionId": SESSION, "cwd": "/work/alpha",
           "timestamp": "2026-03-01T10:00:00Z", "message": {"role": kind, "content": content}}
    rec.update(extra)
    return rec


def write_jsonl(path, records, raw_lines=()):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
        for line in raw_lines:
            fh.write(line + "\n")


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def read(self, records, raw_lines=()):
        path = os.path.join(self.tmp, "proj", "s.jsonl")
        write_jsonl(path, records, raw_lines)
        return claude.read(path)

    def texts(self, result):
        return [t["text"] for t in result.turns]


class NormalizeTest(unittest.TestCase):
    def test_ansi_and_control_chars_stripped(self):
        raw = "\x1b[31mred\x1b[0m \x1b]0;title\x07ok\x07\x00 tab\tline\r\nnext \x9b"
        self.assertEqual(normalize.clean_text(raw), "red ok tab\tline\nnext ")

    def test_cap_and_truncated_flag(self):
        turn = normalize.build_turn("s", "p", "t", 0, "user", "x" * 25000, [])
        self.assertEqual(len(turn["text"]), normalize.TEXT_CAP)
        self.assertTrue(turn["truncated"])
        short = normalize.build_turn("s", "p", "t", 0, "user", "x" * 20000, [])
        self.assertFalse(short["truncated"])

    def test_empty_turn_dropped_but_tool_only_kept(self):
        self.assertIsNone(normalize.build_turn("s", "p", "t", 0, "user", " \n", []))
        turn = normalize.build_turn("s", "p", "t", 0, "assistant", "", ["Grep"])
        self.assertEqual(turn["tools"], ["Grep"])


class ClaudeReaderTest(TempDirCase):
    def test_string_and_block_content(self):
        result = self.read([
            record("user", "plain quokka question"),
            record("assistant", [{"type": "text", "text": "block "}, {"type": "text", "text": "answer"}]),
        ])
        self.assertEqual(self.texts(result), ["plain quokka question", "block \n\nanswer"])
        self.assertEqual([t["idx"] for t in result.turns], [0, 1])
        self.assertEqual(result.session_id, SESSION)
        self.assertEqual(result.turns[0]["project"], "/work/alpha")

    def test_tool_use_name_kept_and_result_body_dropped(self):
        result = self.read([
            record("assistant", [{"type": "tool_use", "name": "Grep", "input": {"q": "inputword"}}]),
            record("user", [{"type": "tool_result", "content": "resultbody pelican"}]),
        ])
        self.assertEqual(len(result.turns), 1)
        self.assertEqual(result.turns[0]["tools"], ["Grep"])
        self.assertEqual(result.turns[0]["text"], "")
        self.assertNotIn("pelican", json.dumps(result.turns))
        self.assertNotIn("inputword", json.dumps(result.turns))

    def test_thinking_dropped(self):
        result = self.read([record("assistant", [
            {"type": "thinking", "thinking": "secret zebrafish"}, {"type": "text", "text": "visible"}])])
        self.assertEqual(self.texts(result), ["visible"])

    def test_sidechain_meta_compact_dropped(self):
        result = self.read([
            record("user", "keep lighthouse"),
            record("user", "sidechain walrus", isSidechain=True),
            record("user", "meta ibex", isMeta=True),
            record("user", "compact heron", isCompactSummary=True),
        ])
        self.assertEqual(self.texts(result), ["keep lighthouse"])
        self.assertEqual(result.skipped_records, 3)

    def test_markup_stripped(self):
        result = self.read([
            record("user", "<system-reminder>otter hidden</system-reminder>visible marmot"),
            record("user", "<local-command-stdout>badger out</local-command-stdout>after"),
            record("user", "<command-name>/clear</command-name><command-args>keep</command-args>"),
            record("assistant", "answer <system-reminder>unclosed otter"),
        ])
        self.assertEqual(self.texts(result), ["visible marmot", "after", "/clearkeep", "answer "])

    def origins(self, result):
        return [(t["text"], t["origin"], t["marked"]) for t in result.turns if t["role"] == "user"]

    def test_origin_kind_decides_first(self):
        result = self.read([
            record("user", "typed hedgehog", origin={"kind": "human"}, turnOrigin="human", promptSource="typed"),
            record("user", "<task-notification>finished pangolin</task-notification>",
                   origin={"kind": "task-notification"}, promptSource="system"),
            record("user", "report from a peer", origin={"kind": "future-kind"}),
            record("user", "human origin wins over a source", origin={"kind": "human"}, promptSource="sdk"),
        ])
        self.assertEqual(self.origins(result), [
            ("typed hedgehog", "human", True),
            ("<task-notification>finished pangolin</task-notification>", "machine", True),
            ("report from a peer", "machine", True),
            ("human origin wins over a source", "human", True),
        ])

    def test_queued_and_accepted_suggestion_are_human(self):
        result = self.read([
            record("user", "queued narwhal", promptSource="queued"),
            record("user", "suggested lemur", promptSource="suggestion_accepted"),
            record("user", "typed gecko", promptSource="typed"),
        ])
        self.assertEqual([o[1:] for o in self.origins(result)], [("human", True)] * 3)

    def test_machine_prompt_sources_and_turn_origins(self):
        result = self.read([
            record("user", "headless brief okapi", turnOrigin="sdk", promptSource="sdk"),
            record("user", "scheduled tapir", turnOrigin="scheduled"),
            record("user", "system source civet", promptSource="system"),
            record("user", "turn level human", turnOrigin="human"),
        ])
        self.assertEqual([o[1:] for o in self.origins(result)],
                         [("machine", True), ("machine", True), ("machine", True), ("human", True)])

    def test_wrapper_text_is_machine_even_when_turn_origin_is_human(self):
        result = self.read([
            record("user", "<bash-stdout>command output</bash-stdout>", turnOrigin="human"),
            record("user", "<system-reminder>injected</system-reminder>typed after a reminder", turnOrigin="human"),
            record("user", "<task-notification>done</task-notification>"),
            record("user", "[Request interrupted by user]"),
            record("user", "<command-name>/clear</command-name>"),
        ])
        self.assertEqual([o[1:] for o in self.origins(result)],
                         [("machine", False), ("human", True), ("machine", False), ("machine", False), ("human", False)])

    def test_unknown_marker_is_human_and_unmarked(self):
        result = self.read([
            record("user", "no marker at all"),
            record("user", "odd shapes", origin="text", turnOrigin=7, promptSource=["x"]),
            record("user", "origin without kind", origin={"name": "x"}),
        ])
        self.assertEqual([o[1:] for o in self.origins(result)], [("human", False)] * 3)

    def test_tool_result_only_turn_is_not_a_turn(self):
        result = self.read([
            record("user", [{"type": "tool_result", "content": "resultbody pelican"}]),
            record("user", "kept", origin={"kind": "human"}),
        ])
        self.assertEqual(self.texts(result), ["kept"])

    def test_assistant_turns_are_machine(self):
        result = self.read([record("assistant", "answer", origin={"kind": "human"})])
        self.assertEqual((result.turns[0]["origin"], result.turns[0]["marked"]), ("machine", True))

    def test_malformed_line_counted(self):
        result = self.read([record("user", "ok")], raw_lines=["{not json", "[1, 2]", "\xff"])
        self.assertEqual(result.malformed_lines, 3)
        self.assertEqual(len(result.turns), 1)

    def test_oversized_line_skipped_and_counted(self):
        path = os.path.join(self.tmp, "proj", "big.jsonl")
        write_jsonl(path, [record("user", "before")])
        with open(path, "ab") as fh:
            fh.write(b"x" * (claude.MAX_LINE_BYTES + 100) + b"\n")
            fh.write((json.dumps(record("user", "after")) + "\n").encode())
        result = claude.read(path)
        self.assertEqual(result.oversized_lines, 1)
        self.assertEqual(self.texts(result), ["before", "after"])

    def test_unknown_schema_large_file_unreadable(self):
        path = os.path.join(self.tmp, "proj", "odd.jsonl")
        write_jsonl(path, [{"kind": "other", "pad": "y" * 200}] * 100)
        self.assertGreater(os.path.getsize(path), claude.FAIL_CLOSED_BYTES)
        result = claude.read(path)
        self.assertTrue(result.unreadable)
        self.assertEqual(result.turns, [])

    def test_unknown_schema_small_file_not_unreadable(self):
        result = self.read([{"kind": "other"}])
        self.assertFalse(result.unreadable)

    def test_unicode_kept(self):
        result = self.read([record("user", "café naïve 日本語")])
        self.assertEqual(self.texts(result), ["café naïve 日本語"])

    def test_discover_sorted_and_missing_root(self):
        write_jsonl(os.path.join(self.tmp, "b", "2.jsonl"), [])
        write_jsonl(os.path.join(self.tmp, "a", "1.jsonl"), [])
        found = claude.discover(self.tmp)
        self.assertEqual([os.path.basename(p) for p in found], ["1.jsonl", "2.jsonl"])
        self.assertEqual(claude.discover(os.path.join(self.tmp, "none")), [])


class IndexTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "projects")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.chmod(self.state, 0o700)
        self.first = os.path.join(self.root, "p1", "one.jsonl")
        self.second = os.path.join(self.root, "p2", "two.jsonl")
        write_jsonl(self.first, [record("user", "quokka sanctuary")])
        write_jsonl(self.second, [record("user", "lighthouse keeper")])
        self.conn = idx.open_for_index(self.state)
        self.addCleanup(self.conn.close)

    def run_index(self):
        return idx.index(self.conn, claude, self.root)

    def hits(self, word):
        return self.conn.execute(
            "SELECT COUNT(*) FROM turns_fts WHERE turns_fts MATCH ?", (cli.fts_query(word),)).fetchone()[0]

    def test_incremental_reindex(self):
        self.assertEqual(self.run_index(), {"reindexed": 2, "unchanged": 0, "removed": 0})
        self.assertEqual(self.run_index(), {"reindexed": 0, "unchanged": 2, "removed": 0})
        with open(self.first, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record("assistant", "wombat appended")) + "\n")
        self.assertEqual(self.run_index(), {"reindexed": 1, "unchanged": 1, "removed": 0})
        self.assertEqual(self.hits("wombat"), 1)
        self.assertEqual(idx.totals(self.conn)["turns"], 3)

    def test_old_schema_index_is_rebuilt_automatically(self):
        self.run_index()
        self.conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
        self.conn.close()
        self.assertEqual(idx.stored_schema_version(self.state), "1")
        self.conn = idx.open_for_index(self.state)
        self.addCleanup(self.conn.close)
        self.assertEqual(idx.stored_schema_version(self.state), idx.SCHEMA_VERSION)
        self.assertEqual(idx.totals(self.conn)["turns"], 0)
        self.assertEqual(self.run_index(), {"reindexed": 2, "unchanged": 0, "removed": 0})
        self.assertEqual(idx.totals(self.conn)["user_human"], 2)

    def test_deleted_file_removed_and_not_found(self):
        self.run_index()
        self.assertEqual(self.hits("lighthouse"), 1)
        os.remove(self.second)
        self.assertEqual(self.run_index(), {"reindexed": 0, "unchanged": 1, "removed": 1})
        self.assertEqual(self.hits("lighthouse"), 0)

    def test_unreadable_file_listed(self):
        bad = os.path.join(self.root, "p3", "bad.jsonl")
        write_jsonl(bad, [{"kind": "other", "pad": "y" * 200}] * 100)
        self.run_index()
        self.assertEqual(idx.unreadable_paths(self.conn), [bad])
        self.assertEqual(idx.totals(self.conn)["unreadable"], 1)

    def test_state_files_private(self):
        mode = lambda p: os.stat(p).st_mode & 0o777
        self.assertEqual(mode(idx.db_path(self.state)), 0o600)
        cli.ensure_state_dir(self.state)
        self.assertEqual(mode(self.state), 0o700)

    def test_nasty_queries_never_raise_and_phrases_work(self):
        self.run_index()
        nasty = ['"', "a OR b", "NEAR(a b)", "(", ")", "text:foo", "*", "^", '"unclosed',
                 "quokka AND", "-quokka", "{x}", "a:b:c", "'", ";", "--", "NOT"]
        for query in nasty:
            match = cli.fts_query(query)
            if match:
                self.conn.execute("SELECT rowid FROM turns_fts WHERE turns_fts MATCH ?", (match,)).fetchall()
        self.assertEqual(cli.fts_query('"'), "")
        self.assertEqual(self.hits('"quokka sanctuary"'), 1)
        self.assertEqual(self.hits('"sanctuary quokka"'), 0)
        self.assertEqual(self.hits("quokka OR zzzz"), 0)


class ConfigTest(TempDirCase):
    def load(self, text):
        home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(home, ".config", "mnemosyne"), exist_ok=True)
        with open(os.path.join(home, ".config", "mnemosyne", "learn.json"), "w") as fh:
            fh.write(text)
        old = os.environ.get("HOME")
        os.environ["HOME"] = home
        try:
            return cli.load_config()
        finally:
            os.environ["HOME"] = old

    def test_valid_and_invalid_configs(self):
        self.assertEqual(self.load('{"harness": "claude"}')["harness"], "claude")
        for bad in ('{"harness": "nosuch"}', '{"extra": 1}', "{", '{"harness": "claude", "harness": "claude"}',
                    '{"transcripts_root": NaN}', "[]", '{"harness": "../x"}'):
            with self.assertRaises(cli.ConfigError, msg=bad):
                self.load(bad)

    def test_curate_keys_default_and_accept_valid_values(self):
        # Given
        text = ('{"curate_enabled": false, "curate_model": "haiku", "curate_interval_days": 14, '
                '"curate_max_calls": 0, "curate_max_usd_per_call": 1}')

        # When
        defaults = self.load("{}")
        loaded = self.load(text)

        # Then
        self.assertEqual((defaults["curate_enabled"], defaults["curate_model"], defaults["curate_interval_days"],
                          defaults["curate_max_calls"], defaults["curate_max_usd_per_call"]),
                         (True, "sonnet", 7, 3, 0.30))
        self.assertEqual((loaded["curate_enabled"], loaded["curate_model"], loaded["curate_interval_days"],
                          loaded["curate_max_calls"], loaded["curate_max_usd_per_call"]),
                         (False, "haiku", 14, 0, 1.0))

    def test_curate_keys_reject_bad_values(self):
        # Given
        bad_values = ('{"curate_enabled": "yes"}', '{"curate_enabled": 1}', '{"curate_model": "--tools"}',
                      '{"curate_model": 5}', '{"curate_interval_days": 0}', '{"curate_interval_days": 91}',
                      '{"curate_interval_days": 1.5}', '{"curate_interval_days": true}', '{"curate_max_calls": -1}',
                      '{"curate_max_calls": 21}', '{"curate_max_calls": "3"}', '{"curate_max_usd_per_call": 0.04}',
                      '{"curate_max_usd_per_call": 1.01}', '{"curate_max_usd_per_call": true}',
                      '{"curate_max_usd_per_call": "0.3"}', '{"curate_bogus": 1}')

        # When
        # Then
        for bad in bad_values:
            with self.assertRaises(cli.ConfigError, msg=bad):
                self.load(bad)

    def test_state_dir_inside_repo_refused(self):
        with self.assertRaises(cli.ConfigError):
            cli.check_state_dir(os.path.join(cli.REPO_ROOT, "kb", "learn", "state"))
        cli.check_state_dir(self.tmp)


class CliTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.projects = os.path.join(self.home, ".claude", "projects")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.projects)

    def cli(self, *argv):
        saved = {key: os.environ.get(key) for key in ("HOME", "KB_LEARN_STATE", "XDG_STATE_HOME")}
        os.environ["HOME"] = self.home
        os.environ["KB_LEARN_STATE"] = self.state
        os.environ.pop("XDG_STATE_HOME", None)
        out, errout = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errout):
                try:
                    code = cli.main(list(argv))
                except SystemExit as exc:
                    code = exc.code
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        return code, out.getvalue(), errout.getvalue()

    def test_same_session_id_in_two_files_is_not_interleaved(self):
        write_jsonl(os.path.join(self.projects, "pa", "a.jsonl"),
                    [record("user", "first alpha"), record("assistant", "second alpha")])
        write_jsonl(os.path.join(self.projects, "pb", "b.jsonl"),
                    [record("user", "first beta"), record("assistant", "second beta")])
        self.assertEqual(self.cli("index")[0], 0)
        code, out, _ = self.cli("show", SESSION[:8])
        self.assertEqual(code, 0)
        lines = out.split("\n")
        self.assertEqual(sum(1 for line in lines if line.startswith("== ")), 2)
        self.assertEqual([line for line in lines if line.endswith(" alpha") or line.endswith(" beta")],
                         ["first alpha", "second alpha", "first beta", "second beta"])
        code, out, _ = self.cli("show", SESSION[:8], "--turn", "1", "--context", "0")
        self.assertEqual(out.count("#1 "), 2)
        self.assertNotIn("#0 ", out)

    def test_control_chars_in_metadata_stay_on_one_line(self):
        esc = "\x1b" + "[31m"
        rec = record("user", "marmot visible", sessionId="sid" + "\n#9 fake" + esc,
                     cwd="/w" + "\nfake project" + esc, timestamp="2026-03-01" + "\nfake ts" + esc)
        rec2 = record("assistant", [{"type": "tool_use", "name": "Tool" + "\nfake tool" + esc}],
                      sessionId=rec["sessionId"], cwd=rec["cwd"], timestamp=rec["timestamp"])
        write_jsonl(os.path.join(self.projects, "pa", "a.jsonl"), [rec, rec2])
        self.assertEqual(self.cli("index")[0], 0)
        code, out, _ = self.cli("search", "marmot")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.rstrip("\n").split("\n")), 2)
        self.assertNotIn("\x1b", out)
        code, out, _ = self.cli("show", "sid")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("\n"), 6)
        self.assertNotIn("\x1b", out)
        code, out, errout = self.cli("status")
        self.assertNotIn("\x1b", out + errout)

    def write_origin_fixture(self):
        write_jsonl(os.path.join(self.projects, "pa", "a.jsonl"), [
            record("user", "typed ocelot question", origin={"kind": "human"}),
            record("user", "queued ocelot followup", promptSource="queued"),
            record("user", "<task-notification>ocelot report</task-notification>",
                   origin={"kind": "task-notification"}),
            record("user", "headless ocelot brief", turnOrigin="sdk"),
            record("user", "unmarked ocelot note"),
            record("user", [{"type": "tool_result", "content": "ocelot body"}]),
            record("assistant", "assistant ocelot answer"),
        ])
        self.assertEqual(self.cli("index")[0], 0)

    def snippets(self, *argv):
        code, out, errout = self.cli("search", "ocelot", "--json", *argv)
        self.assertEqual(code, 0, errout)
        return sorted((h["role"], h["origin"]) for h in json.loads(out))

    def test_search_defaults_to_human_user_and_assistant_turns(self):
        self.write_origin_fixture()
        self.assertEqual(self.snippets(), [("assistant", "machine"), ("user", "human")] + [("user", "human")] * 2)
        self.assertEqual(self.snippets("--role", "user"), [("user", "human")] * 3)
        self.assertEqual(self.snippets("--role", "assistant"), [("assistant", "machine")])

    def test_include_machine_adds_machine_user_turns(self):
        self.write_origin_fixture()
        everything = [("assistant", "machine")] + [("user", "human")] * 3 + [("user", "machine")] * 2
        self.assertEqual(self.snippets("--include-machine"), everything)
        self.assertEqual(self.snippets("--include-machine", "--role", "user"), everything[1:])
        code, out, _ = self.cli("search", "report", "--include-machine")
        self.assertIn("user (machine)", out)
        self.assertEqual(self.cli("search", "report")[1], "")

    def test_show_marks_machine_turns(self):
        self.write_origin_fixture()
        code, out, _ = self.cli("show", SESSION[:8])
        self.assertEqual(code, 0)
        self.assertEqual(out.count("[machine]"), 2)

    def test_status_counts_by_origin(self):
        self.write_origin_fixture()
        code, out, _ = self.cli("status")
        self.assertEqual(code, 0)
        self.assertIn("user_human: 3\n", out)
        self.assertIn("user_machine: 2\n", out)
        self.assertIn("user_unmarked: 1\n", out)
        self.assertIn("turns: 6\n", out)

    def test_old_schema_index_search_asks_for_index_and_index_rebuilds(self):
        self.write_origin_fixture()
        conn = sqlite3.connect(os.path.join(self.state, "index.db"))
        conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
        conn.commit()
        conn.close()
        code, _, errout = self.cli("search", "ocelot")
        self.assertEqual(code, 2)
        self.assertIn("kb-learn index", errout)
        code, out, errout = self.cli("index")
        self.assertEqual(code, 0, errout)
        self.assertIn("rebuilding", errout)
        self.assertIn("files_reindexed: 1", out)
        self.assertEqual(len(self.snippets()), 4)

    def test_search_database_error_exits_2(self):
        os.makedirs(self.state, mode=0o700)
        conn = sqlite3.connect(os.path.join(self.state, "index.db"))
        conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO meta VALUES('schema_version', ?)", (idx.SCHEMA_VERSION,))
        conn.commit()
        conn.close()
        code, out, errout = self.cli("search", "quokka")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("search failed", errout)

    def test_empty_json_search_prints_empty_list(self):
        write_jsonl(os.path.join(self.projects, "pa", "a.jsonl"), [record("user", "quokka")])
        self.cli("index")
        code, out, errout = self.cli("search", "nomatchword", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [])
        self.assertIn("No results", errout)

    def test_corrupt_index_recovers_with_full(self):
        write_jsonl(os.path.join(self.projects, "pa", "a.jsonl"), [record("user", "quokka")])
        os.makedirs(self.state, mode=0o700)
        db = os.path.join(self.state, "index.db")
        with open(db, "wb") as fh:
            fh.write(b"this is not a database" * 50)
        code, _, errout = self.cli("index")
        self.assertEqual(code, 2)
        self.assertIn("index --full", errout)
        code, _, errout = self.cli("index", "--full")
        self.assertEqual(code, 0, errout)
        self.assertEqual(os.stat(db).st_mode & 0o777, 0o600)
        self.assertEqual(self.cli("search", "quokka")[0], 0)

    def test_state_dir_in_repo_refused_by_identity(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(os.path.join(cli.REPO_ROOT, "kb"), link)
        with self.assertRaises(cli.ConfigError):
            cli.check_state_dir(os.path.join(link, "learn", "newstate"))
        self.state = os.path.join(link, "learn", "newstate")
        code, _, errout = self.cli("status")
        self.assertEqual(code, 2)
        self.assertIn("inside the mnemosyne repo", errout)
        self.assertFalse(os.path.exists(os.path.join(cli.REPO_ROOT, "kb", "learn", "newstate")))

    def test_state_dir_in_repo_refused_with_different_case(self):
        parent, name = os.path.split(cli.REPO_ROOT)
        variant = os.path.join(parent, name.swapcase())
        try:
            same = os.path.samefile(variant, cli.REPO_ROOT)
        except OSError:
            same = False
        if not same:
            self.skipTest("filesystem is case-sensitive")
        with self.assertRaises(cli.ConfigError):
            cli.check_state_dir(os.path.join(variant, "kb", "learn", "newstate"))

    def test_ensure_state_dir_creates_private_dirs_despite_umask(self):
        target = os.path.join(self.tmp, "outer", "inner")
        old = os.umask(0)
        try:
            cli.ensure_state_dir(target)
        finally:
            os.umask(old)
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.dirname(target)).st_mode & 0o777, 0o700)
        cli.ensure_state_dir(target)

    def test_ensure_state_dir_refuses_open_existing_dir(self):
        shared = os.path.join(self.tmp, "shared")
        os.mkdir(shared)
        os.chmod(shared, 0o755)
        with self.assertRaises(cli.ConfigError) as ctx:
            cli.ensure_state_dir(shared)
        self.assertIn("chmod 700", str(ctx.exception))
        self.assertEqual(os.stat(shared).st_mode & 0o777, 0o755)

    def mkdir_lost_race(self, target, make):
        real_mkdir = os.mkdir

        def racing_mkdir(path, mode=0o777):
            if path == target:
                make(path)
            return real_mkdir(path, mode)

        return mock.patch("cli.os.mkdir", side_effect=racing_mkdir)

    def test_ensure_state_dir_tolerates_losing_the_mkdir_race(self):
        target = os.path.join(self.tmp, "outer", "inner")
        real_mkdir = os.mkdir

        def other_process(path):
            real_mkdir(path, 0o700)

        with self.mkdir_lost_race(target, other_process):
            cli.ensure_state_dir(target)
        self.assertTrue(os.path.isdir(target))
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o700)

    def test_ensure_state_dir_refuses_file_created_by_the_race_winner(self):
        target = os.path.join(self.tmp, "outer", "inner")

        def other_process(path):
            with open(path, "w"):
                pass

        with self.mkdir_lost_race(target, other_process):
            with self.assertRaises(cli.ConfigError) as ctx:
                cli.ensure_state_dir(target)
        self.assertIn("not a directory", str(ctx.exception))

    def test_ensure_state_dir_refuses_open_dir_created_by_the_race_winner(self):
        target = os.path.join(self.tmp, "outer", "inner")
        real_mkdir = os.mkdir

        def other_process(path):
            real_mkdir(path, 0o755)
            os.chmod(path, 0o755)

        with self.mkdir_lost_race(target, other_process):
            with self.assertRaises(cli.ConfigError) as ctx:
                cli.ensure_state_dir(target)
        self.assertIn("chmod 700", str(ctx.exception))
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o755)


def upkeep_record(batch="m3f9a01b"):
    return {"kind": "gap", "targets": [], "reason": "zero_result_query",
            "signals": {"window_days": 30, "coverage_days": 40, "pushes": 0, "push_sessions": 0, "opens": 0,
                        "co_open_sessions": 0, "searches_empty": 3, "query_sessions": 2, "description_chars": 0,
                        "overlap": 0.0, "similarity_method": "none"},
            "change": {"query": "how to rotate the token", "searches": 3, "sessions": 2}, "note": "",
            "leak_flag": False, "leak_reasons": [], "private_input": False, "model": "", "batch": batch,
            "created_at": "2026-03-04T10:00:00Z"}


class UpkeepCliTest(TempDirCase):
    cli = CliTest.cli

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.kb = os.path.join(self.tmp, "kb")
        os.makedirs(os.path.join(self.home, ".claude", "projects"))
        os.makedirs(os.path.join(self.kb, "private", "rules"))
        os.makedirs(os.path.join(self.kb, "entries", "rules"))
        os.mkdir(self.state, 0o700)
        env = mock.patch.dict(os.environ, {"KB_ROOT": self.kb, "HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        for key in ("KB_LEARN_CHILD", "KB_EVENTS_LOG", "KB_LEARN_TEST", "KB_LEARN_NOW", "XDG_STATE_HOME"):
            os.environ.pop(key, None)

    def stage(self):
        with review.review_lock(self.state):
            return curate.stage_batch(self.state, [upkeep_record()])[0]

    def test_curate_dry_run_prints_coverage_and_calls_nothing(self):
        # Given
        runner = mock.Mock()

        # When
        with mock.patch.object(review, "default_runner", runner):
            code, out, _ = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("coverage: 0 days of usage log (usage kinds need 30, prune needs 90)", out)
        self.assertIn("worst_case_spend: USD 0.00", out)
        self.assertIn("similarity_method: none", out)
        runner.assert_not_called()

    def test_curate_dry_run_prints_the_day_gates(self):
        # Given
        gate = {"coverage_days": 95, "usage_sessions": 25, "usage_days": 3, "prune_sessions": 22, "prune_days": 7,
                "usage_ready": False, "prune_ready": False}
        result = {"status": "skipped", "reason": "gate", "calls": 0, "staged": 0, "ids": [], "by_kind": {},
                  "gate": gate, "candidates": [], "worst_case_usd": 0.0}

        # When
        with mock.patch.object(curate, "curate_pass", return_value=result):
            code, out, _ = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("usage_ready: no (sessions 25, need 20; days 3, need 10)", out)
        self.assertIn("prune_ready: no (sessions 22, need 20; days 7, need 30)", out)

    def test_curate_dry_run_says_which_families_are_still_gated(self):
        # Given
        gate = {"coverage_days": 3, "usage_sessions": 1, "usage_days": 1, "prune_sessions": 1, "prune_days": 1,
                "usage_ready": False, "prune_ready": False}
        cand = {"kind": "shorten", "reason": "long_description", "targets": [{"slug": "long-note", "store": "private"}],
                "signals": dict(dict((key, 0) for key in signals.SIGNAL_KEYS), similarity_method="none"), "query": "", "queries": []}
        result = {"status": "ok", "reason": None, "calls": 0, "staged": 0, "ids": [], "by_kind": {},
                  "gate": gate, "candidates": [cand], "worst_case_usd": 0.3}

        # When
        with mock.patch.object(curate, "curate_pass", return_value=result):
            code, out, _ = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("gated: retag, rewrite, merge and gap wait for usage_ready", out)
        self.assertIn("gated: prune waits for prune_ready", out)
        self.assertIn("candidate: shorten  long-note(private)  long_description", out)
        self.assertNotIn("would skip", out)

    def test_curate_dry_run_json_has_the_gate(self):
        # Given
        # an empty usage log under the fake home

        # When
        code, out, _ = self.cli("curate", "--dry-run", "--json")

        # Then
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["gate"]["coverage_days"], 0)
        self.assertEqual((data["gate"]["prune_sessions"], data["gate"]["prune_days"]), (0, 0))
        self.assertEqual(data["candidates"], [])

    def test_curate_dry_run_works_without_a_state_dir(self):
        # Given
        shutil.rmtree(self.state)

        # When
        code, out, _ = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(self.state))

    def test_curate_refuses_inside_a_reviewer_child(self):
        # Given
        with mock.patch.dict(os.environ, {review.CHILD_ENV: "1"}):
            # When
            code, _, errout = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual(code, 2)
        self.assertIn("refusing to curate", errout)

    def test_curate_refuses_when_off(self):
        # Given
        cfg = dict(cli.load_config(), curate_enabled=False)

        # When
        with mock.patch.object(cli, "load_config", lambda: cfg):
            code, _, errout = self.cli("curate")

        # Then
        self.assertEqual(code, 2)
        self.assertIn("curate_enabled", errout)

    def test_curate_rejects_a_max_calls_outside_the_range(self):
        # Given
        # the range is 0 to 20

        # When
        code, _, errout = self.cli("curate", "--max-calls", "21")

        # Then
        self.assertEqual(code, 1)
        self.assertIn("--max-calls must be from 0 to 20", errout)

    def test_curate_real_run_without_coverage_skips_and_calls_nothing(self):
        # Given
        runner = mock.Mock()

        # When
        with mock.patch.object(review, "default_runner", runner):
            code, out, _ = self.cli("curate")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("status: skipped (coverage)", out)
        self.assertIn("staged: 0", out)
        runner.assert_not_called()

    def test_curate_auth_error_exits_2_with_the_token_message(self):
        # Given
        def fail(*args, **kwargs):
            raise review.AuthError("x")

        # When
        with mock.patch.object(curate, "curate_pass", fail):
            code, _, errout = self.cli("curate")

        # Then
        self.assertEqual(code, 2)
        self.assertIn(review.AUTH_MESSAGE, errout)

    def test_curate_passes_kinds_limits_and_a_spend_gate(self):
        # Given
        seen = {}

        def fake(state, cfg, kb_root, runner, now, rows, allow_call, log, kinds=None, dry_run=False, max_calls=None, **rest):
            seen.update(kinds=kinds, max_calls=max_calls, dry_run=dry_run, first=allow_call())
            runner_used = runner
            with mock.patch.object(review, "default_runner", lambda *a, **k: "answer"):
                runner_used("s", "i", "m", 0.3)
            seen["second"] = allow_call()
            return {"status": "ok", "reason": None, "calls": 1, "staged": 0, "ids": [], "by_kind": {}, "gate": {},
                    "candidates": [], "worst_case_usd": 0.0}

        # When
        with mock.patch.object(curate, "curate_pass", fake):
            code, _, _ = self.cli("curate", "--kind", "shorten", "--kind", "gap", "--kind", "shorten",
                                  "--max-calls", "2", "--max-usd", "0.4")

        # Then
        self.assertEqual(code, 0)
        self.assertEqual((seen["kinds"], seen["max_calls"], seen["dry_run"]), (["shorten", "gap"], 2, False))
        self.assertIsNone(seen["first"])
        self.assertEqual(seen["second"], "spend")

    def test_review_list_shows_the_upkeep_block_and_json_key(self):
        # Given
        cid = self.stage()

        # When
        code, out, _ = self.cli("review", "list")
        json_code, json_out, _ = self.cli("review", "list", "--json")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("upkeep proposals:", out)
        self.assertNotIn("no proposals", out)
        self.assertIn(cid, out)
        self.assertEqual(json_code, 0)
        data = json.loads(json_out)
        self.assertEqual(sorted(data), ["filtered", "items", "upkeep"])
        self.assertEqual(data["upkeep"][0]["id"], cid)

    def test_review_list_with_nothing_staged_keeps_the_old_text(self):
        # Given
        # an empty state dir

        # When
        code, out, _ = self.cli("review", "list")

        # Then
        self.assertEqual((code, out), (0, "no proposals\n"))

    def test_review_show_prints_an_upkeep_proposal(self):
        # Given
        cid = self.stage()

        # When
        code, out, _ = self.cli("review", "show", cid)

        # Then
        self.assertEqual(code, 0)
        self.assertIn("how to rotate the token", out)

    def test_accept_store_or_revision_on_an_upkeep_id_is_a_usage_error(self):
        # Given
        cid = self.stage()

        # When
        store_code, _, store_err = self.cli("review", "accept", cid, "--store", "private")
        revision_code, _, _ = self.cli("review", "accept", cid, "--revision")

        # Then
        self.assertEqual((store_code, revision_code), (1, 1))
        self.assertIn("session proposals only", store_err)
        self.assertEqual(curate.count_pending(self.state), 1)

    def test_accept_and_reject_route_upkeep_ids(self):
        # Given
        first = self.stage()

        # When
        accept_code, accept_out, _ = self.cli("review", "accept", first)
        second = self.stage()
        reject_code, _, _ = self.cli("review", "reject", second, "--reason", "no")

        # Then
        self.assertEqual((accept_code, reject_code), (0, 0))
        self.assertIn(first, accept_out)
        self.assertEqual(curate.count_pending(self.state), 0)

    def test_apply_marks_without_a_marks_file_exits_0(self):
        # Given
        # no marks file under the fake home

        # When
        code, out, _ = self.cli("review", "apply-marks")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("marks: accepted 0, rejected 0, stale 0, refused 0", out)

    def test_apply_marks_busy_lock_exits_0_quietly(self):
        # Given
        def busy(*args, **kwargs):
            raise review.ReviewBusy("another review is running")

        # When
        with mock.patch.object(marks, "apply_marks", busy):
            code, out, errout = self.cli("review", "apply-marks")

        # Then
        self.assertEqual((code, out, errout), (0, "", ""))

    def test_apply_marks_bad_file_exits_2_with_one_line(self):
        # Given
        path = marks.marks_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("{not json")

        # When
        code, _, errout = self.cli("review", "apply-marks")

        # Then
        self.assertEqual(code, 2)
        self.assertEqual(len(errout.strip().splitlines()), 1)
        self.assertTrue(errout.startswith("kb-learn: "))

    def test_apply_marks_reports_a_quarantined_file_and_exits_0(self):
        # Given
        moved = os.path.join(self.tmp, "review-marks.json.bad-20260305T080000Z")

        def fake(state, kb_root, path, **kwargs):
            return {"accepted": 0, "rejected": 0, "stale": 0, "refused": 0, "stale_ids": [], "quarantined": moved}

        # When
        with mock.patch.object(marks, "apply_marks", fake):
            code, out, _ = self.cli("review", "apply-marks")

        # Then
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "marks file not trusted: moved to " + moved)

    def test_apply_marks_never_rewrites_the_file_for_a_non_default_state_dir(self):
        # Given
        seen = {}

        def fake(state, kb_root, path, dry_run=False, log=None, holds_lock=False, rewrite_file=True):
            seen.update(rewrite=rewrite_file, dry=dry_run)
            return {"accepted": 0, "rejected": 0, "stale": 0, "refused": 0, "stale_ids": []}

        # When
        with mock.patch.object(marks, "apply_marks", fake):
            code, out, _ = self.cli("review", "apply-marks", "--dry-run")

        # Then
        self.assertEqual(code, 0)
        self.assertEqual(seen, {"rewrite": False, "dry": True})
        self.assertIn("(dry run)", out)

    def test_review_export_says_why_nothing_is_written_for_a_non_default_state_dir(self):
        # Given
        # KB_LEARN_STATE is a temp dir, not the default

        # When
        code, out, _ = self.cli("review", "export")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("not written: the state dir is not the default", out)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(marks.marks_path()), review_queue.QUEUE_NAME)))

    def test_queue_export_runs_after_the_decisions_and_never_changes_the_exit_code(self):
        # Given
        calls = []

        def boom(state, default, *rest, **kw):
            calls.append(state)
            raise RuntimeError("export broke")

        cid = self.stage()

        # When
        with mock.patch.object(review_queue, "export_if_default", boom):
            reject_code, _, _ = self.cli("review", "reject", cid)
            list_code, _, _ = self.cli("review", "list")
            dry_code, _, _ = self.cli("curate", "--dry-run")

        # Then
        self.assertEqual((reject_code, list_code, dry_code), (0, 0, 0))
        self.assertEqual(len(calls), 2)

    def test_status_line_counts_session_and_upkeep_proposals(self):
        # Given
        self.stage()

        # When
        code, out, _ = self.cli("status", "--line")

        # Then
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "kb-learn: 1 proposals waiting (kb-learn review list)")

    def test_status_prints_the_curation_lines(self):
        # Given
        self.stage()

        # When
        code, out, _ = self.cli("status")

        # Then
        self.assertEqual(code, 0)
        self.assertIn("curation_pending: 1\n", out)
        self.assertIn("curation_last_pass: never\n", out)
        self.assertIn("curation_coverage_days: 0\n", out)


if __name__ == "__main__":
    unittest.main()
