from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/verify/maven-runner/scripts/run_maven.py"

spec = importlib.util.spec_from_file_location("run_maven", SCRIPT_PATH)
assert spec and spec.loader
run_maven = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_maven)


class MavenRunnerPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "sample-service"
        self.repo.mkdir(parents=True)
        (self.repo / "pom.xml").write_text("<project/>\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *args: str) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_maven.main(["--repo", str(self.repo), *args])
        return rc, buf.getvalue()

    def _write_mvnw(self, script_body: str) -> None:
        mvnw = self.repo / "mvnw"
        mvnw.write_text("#!/bin/sh\n" + script_body + "\n", encoding="utf-8")
        mvnw.chmod(0o755)

    def test_pass_keeps_noisy_logs_out_of_stdout(self) -> None:
        self._write_mvnw("printf 'Downloading 1000 artifacts...\\n[INFO] BUILD SUCCESS\\n'")
        rc, out = self._run("--action", "build")
        self.assertEqual(rc, 0)
        self.assertIn("STATUS=PASS", out)
        self.assertNotIn("Downloading 1000 artifacts", out)

    def test_compiler_failure_filters_maven_help_boilerplate_and_extracts_error(self) -> None:
        self._write_mvnw(
            "printf '[INFO] Scanning for projects...\\n"
            "[ERROR] /src/OrderServiceImpl.java:[42,15] incompatible types:\\n"
            "  required: com.acme.orders.Account\\n"
            "  found:    java.lang.String\\n"
            "[INFO] 1 error\\n"
            "[ERROR] -> [Help 1] http://cwiki.apache.org/confluence/...\\n"
            "[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch.\\n'\n"
            "exit 1"
        )
        rc, out = self._run("--action", "build")
        self.assertEqual(rc, 1)
        self.assertIn("STATUS=FAIL", out)
        self.assertIn("OrderServiceImpl.java:[42,15] incompatible types:", out)
        self.assertIn("required: com.acme.orders.Account", out)
        self.assertIn("found:    java.lang.String", out)
        self.assertNotIn("To see the full stack trace", out)
        self.assertNotIn("[Help 1]", out)

    def test_surefire_report_extracts_deep_caused_by_and_strips_reflection_noise(self) -> None:
        noisy_frames = "\\n".join(
            f"\\tat org.junit.jupiter.engine.execution.Frame{i}.invoke(Frame{i}.java:{i})"
            for i in range(1, 25)
        )
        self._write_mvnw(
            "mkdir -p core/target/surefire-reports\n"
            "printf 'Test set: FooTest\\nTests run: 2, Failures: 0, Errors: 1 <<< ERROR!\\n"
            "FooTest.shouldCreateOrder  Time elapsed: 0.05 s  <<< ERROR!\\n"
            "java.lang.IllegalStateException: Failed to load ApplicationContext\\n"
            f"{noisy_frames}\\n"
            "Caused by: java.sql.SQLException: Missing table ORDER_ASSIGNMENTS\\n"
            "\\tat com.acme.orders.OrderServiceImpl.createExtra(OrderServiceImpl.java:188)\\n' "
            "> core/target/surefire-reports/FooTest.txt\n"
            "exit 1"
        )
        rc, out = self._run("--action", "test")
        self.assertEqual(rc, 1)
        self.assertIn("Caused by: java.sql.SQLException: Missing table ORDER_ASSIGNMENTS", out)
        self.assertIn("OrderServiceImpl.createExtra(OrderServiceImpl.java:188)", out)
        self.assertNotIn("org.junit.jupiter.engine.execution.Frame10", out)

    def test_surefire_report_extracted_and_tests_csv_substituted(self) -> None:
        cmd = (
            "mkdir -p core/target/surefire-reports && "
            "printf 'Test set: FooTest\\nTests run: 2, Failures: 1 <<< FAILURE!\\n"
            "FooTest.shouldAllowReseller  Time elapsed: 0.05 s  <<< FAILURE!\\n"
            "java.lang.AssertionError: expected location created\\n' "
            "> core/target/surefire-reports/FooTest.txt && "
            "printf 'SELECTED=%s\\n' {tests_csv} > selected.txt && exit 1"
        )
        rc, out = self._run(
            "--action", "test",
            "--command", cmd,
            "--test", "FooTest",
            "--test", "BarTest#case2",
        )
        self.assertEqual(rc, 1)
        self.assertEqual((self.repo / "selected.txt").read_text(encoding="utf-8").strip(), "SELECTED=FooTest,BarTest#case2")
        self.assertIn("[surefire] core/target/surefire-reports/FooTest.txt:", out)
        self.assertIn("AssertionError: expected location created", out)

    def test_plugin_installs_via_setup(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "--skip-checks", "add", "maven-runner"], root=temp_root)
            self.assertEqual(rc, 0)
            self.assertTrue((temp_root / ".agents/skills/maven-runner/scripts/run_maven.py").is_file())
            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `maven-runner`", agents_md)


if __name__ == "__main__":
    unittest.main()
