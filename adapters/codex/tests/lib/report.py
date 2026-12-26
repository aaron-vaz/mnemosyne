"""unittest runner that prints one PASS or FAIL line per test and a final count."""
import sys
import unittest


class Result(unittest.TextTestResult):
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1
        print(f"  PASS: {test.id().split('.', 1)[1]}", flush=True)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        print(f"  FAIL: {test.id()}", flush=True)

    def addError(self, test, err):
        super().addError(test, err)
        print(f"  FAIL: {test.id()}", flush=True)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            print(f"  FAIL: {subtest.id()}", flush=True)


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])
    result = unittest.TextTestRunner(resultclass=Result, verbosity=0).run(suite)
    print(f"{result.passed} passed, {len(result.failures) + len(result.errors)} failed", flush=True)
    sys.exit(0 if result.wasSuccessful() else 1)
