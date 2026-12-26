import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "lib")]
import report
from support import PYTHON, Fixture

GENERATORS = ("rules/build_rules.py", "hooks/build_hooks.py", "agents/build_agents.py", "skills/build_skills.py")
STUB = """import os, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--out") + 1])
name = Path(__file__).stem
(out / name).write_text(os.environ["MNEMOSYNE_CODEX_OUT"])
extra = Path(__file__).with_suffix(".extra")
if extra.exists():
    exec(extra.read_text())
"""


class Build(Fixture):
    def setUp(self):
        super().setUp()
        for generator in GENERATORS:
            self.put(self.adapter / generator, STUB)
        self.env["CDX_PYTHON"] = PYTHON

    def build(self, *args, shell="bash"):
        command = [shell, str(self.adapter / "build.sh"), *args]
        return subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=120)

    def ok(self, *args):
        result = self.build(*args)
        self.assertEqual(0, result.returncode, result.stderr)
        return result

    def leftovers(self):
        return sorted(p.name for p in self.out.parent.iterdir() if p != self.out)

    def break_generator(self, code):
        self.put(self.adapter / "skills/build_skills.extra", code)

    def test_build_and_check(self):
        # Given
        self.ok()

        # When
        check = self.build("--check")

        # Then
        self.assertEqual(0, check.returncode, check.stderr)
        for name in (".cdx-generated", "AGENTS.md", "config.toml", "build_rules"):
            self.assertTrue((self.out / name).is_file(), name)
        self.assertEqual(str(self.out), (self.out / "build_rules").read_text())
        self.assertEqual([], self.leftovers())

    def test_check_reports_stale_without_writing(self):
        # Given
        self.ok()
        self.put(self.root / "global/persona.md", "STALE-MARK\n")

        # When
        check = self.build("--check")

        # Then
        self.assertEqual(1, check.returncode)
        self.assertIn("stale", check.stderr)
        self.assertNotIn("STALE-MARK", (self.out / "AGENTS.md").read_text())

    def test_failed_build_keeps_the_old_out(self):
        # Given
        self.ok()
        before = (self.out / "AGENTS.md").read_text()
        self.put(self.root / "global/persona.md", "STALE-MARK\n")
        self.break_generator("sys.exit('build-skills: no')")

        # When
        result = self.build()

        # Then
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(before, (self.out / "AGENTS.md").read_text())
        self.assertEqual([], self.leftovers())

    def fail_the_swap(self):
        """A mv that fails for the staged directory only."""
        shim = self.put(self.tmp / "shim/mv",
                        f'#!/bin/sh\ncase "$1" in *.new.*) exit 1 ;; esac\nexec {shutil.which("mv")} "$@"\n')
        os.chmod(shim, 0o755)
        self.env["PATH"] = f"{shim.parent}:{self.env['PATH']}"

    def test_failed_swap_puts_the_old_out_back(self):
        # Given
        self.ok()
        before = (self.out / "AGENTS.md").read_text()
        self.put(self.root / "global/persona.md", "STALE-MARK\n")
        self.fail_the_swap()

        # When
        result = self.build()

        # Then
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(before, (self.out / "AGENTS.md").read_text())
        self.assertEqual([], self.leftovers())

    def test_undeletable_old_out_does_not_block(self):
        # Given
        self.ok()
        stuck = self.out / "stuck"
        self.put(stuck / "file", "x")
        os.chmod(stuck, 0o500)
        self.addCleanup(lambda: [os.chmod(p, 0o700) for p in self.out.parent.glob("out*/stuck")])

        # When
        first = self.build()
        second = self.build()

        # Then
        self.assertEqual((0, 0), (first.returncode, second.returncode), first.stderr + second.stderr)
        self.assertIn("WARNING cannot remove", first.stderr)
        self.assertTrue((self.out / "config.toml").is_file())

    def test_a_killed_swap_is_recovered(self):
        # Given a run that died after the old out/ was renamed away, and a generator that now fails
        self.ok()
        before = (self.out / "AGENTS.md").read_text()
        self.out.rename(f"{self.out}.old.123")
        Path(f"{self.out}.new.abc").mkdir()
        self.break_generator("sys.exit('build-skills: no')")

        # When
        self.build()

        # Then
        self.assertEqual(before, (self.out / "AGENTS.md").read_text())
        self.assertEqual([], self.leftovers())

    def test_missing_generator(self):
        # Given
        (self.adapter / "agents/build_agents.py").unlink()

        # When
        result = self.build()

        # Then
        self.assertEqual(1, result.returncode)
        self.assertIn("required generator missing", result.stderr)

    def test_paths_into_the_stage_are_refused(self):
        for code, message in (("os.symlink(out / name, out / 'link')", "symlink"),
                              ("(out / 'ref').write_text(str(out))", "names the staging")):
            with self.subTest(message=message):
                # Given
                self.break_generator(code)

                # When
                result = self.build()

                # Then
                self.assertEqual(1, result.returncode)
                self.assertIn(message, result.stderr)

    def test_stale_locks_are_cleared(self):
        lock = Path(str(self.out) + ".lock")
        ended = subprocess.Popen(["true"])
        ended.wait()
        # The test process is alive but is not a build, as after PID reuse.
        for holder in (str(ended.pid), str(os.getpid()), None):
            with self.subTest(holder=holder):
                # Given
                lock.mkdir(parents=True)
                if holder:
                    (lock / "pid").write_text(holder + "\n")

                # When
                self.ok()

                # Then
                self.assertFalse(lock.exists())

    def test_live_holder_blocks(self):
        # Given
        script = self.put(self.tmp / "holder/build.sh", "sleep 60\n:\n")
        holder = subprocess.Popen(["bash", str(script)])
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        lock = Path(str(self.out) + ".lock")
        self.put(lock / "pid", str(holder.pid))

        # When
        result = self.build()

        # Then
        self.assertEqual(1, result.returncode)
        self.assertIn("holds", result.stderr)
        self.assertTrue((lock / "pid").exists())

    def test_guard(self):
        foreign = self.tmp / "foreign/out"
        self.put(foreign / "keep", "mine")
        for target, message in ((foreign, "marker"), (self.tmp / "other", "named 'out'"),
                                (self.adapter / "out", "inside the clone")):
            with self.subTest(target=target):
                # Given / When
                result = self.build("--out", str(target))

                # Then
                self.assertEqual(1, result.returncode)
                self.assertIn(message, result.stderr)
        self.assertEqual("mine", (foreign / "keep").read_text())

    def test_no_python_exits_3(self):
        # Given
        tools = self.tmp / "tools"
        tools.mkdir()
        for tool in ("bash", "dirname", "find", "sed", "sort"):
            (tools / tool).symlink_to(shutil.which(tool))
        del self.env["CDX_PYTHON"]
        self.env["PATH"] = str(tools)

        # When
        result = self.build()

        # Then
        self.assertEqual(3, result.returncode, result.stderr)
        self.assertFalse(self.out.exists())


class FindPython(Fixture):
    def find(self, shell):
        script = 'source "$1" && codex_python'
        return subprocess.run([shell, "-c", script, shell, str(self.adapter / "find-python.sh")],
                              env=self.env, capture_output=True, text=True)

    def fake(self, path, works=True):
        self.put(path, "#!/bin/sh\nexit %d\n" % (0 if works else 1))
        os.chmod(path, 0o755)
        return path

    def test_order_and_pyenv_fallback(self):
        tools = self.tmp / "tools"
        tools.mkdir()
        for tool in ("find", "sed", "sort"):
            (tools / tool).symlink_to(shutil.which(tool))
        versions = self.home / ".pyenv/versions"
        for version, works in (("3.11.9", True), ("3.12.2", True), ("3.12.13", True), ("3.14.0", False),
                               ("3.9.1", True)):
            self.fake(versions / version / "bin/python", works)
        self.fake(tools / "python3.12", works=False)
        for shell in ("bash", "zsh"):
            binary = shutil.which(shell)
            if not binary:
                continue
            self.env["PATH"] = str(tools)
            with self.subTest(shell=shell, case="pyenv"):
                # Given / When
                result = self.find(binary)

                # Then
                self.assertEqual(str(versions / "3.12.13/bin/python"), result.stdout.strip(), result.stderr)
            with self.subTest(shell=shell, case="override"):
                self.env["CDX_PYTHON"] = str(self.fake(self.tmp / "mine"))
                self.assertEqual(str(self.tmp / "mine"), self.find(binary).stdout.strip())
                del self.env["CDX_PYTHON"]


report.run()
