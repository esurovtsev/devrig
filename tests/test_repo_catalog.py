from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "catalog/workspace/repo-catalog/scripts/inspect_repo.py"

spec = importlib.util.spec_from_file_location("inspect_repo", SCRIPT_PATH)
assert spec and spec.loader
inspect_repo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspect_repo)


def init_git_repo(path: Path, files: dict[str, str], remote: str = "git@github.com:acme/demo.git") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=path, check=True)
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "--no-verify", "-qm", "init"],
        cwd=path,
        check=True,
    )
    return path


class RepoCatalogPluginTest(unittest.TestCase):
    def test_inspect_maven_repo_and_ignore_untracked_scratch_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_git_repo(
                root / "billing-api",
                {
                    ".sdkmanrc": "java=21.0.8-amzn\n",
                    "mvnw": "#!/bin/sh\n",
                    "pom.xml": "<project><modules><module>core</module></modules>"
                               "<build><plugins><plugin>spotless-maven-plugin</plugin></plugins></build></project>\n",
                    "README.md": "# Billing API\n",
                    "AGENTS.md": "# Instructions\n",
                    ".agents/skills/testing/SKILL.md": "---\ndescription: Prefer integration tests\n---\n# Testing\n",
                    "run_tests.sh": "#!/bin/sh\n",
                },
            )
            # Untracked personal scratch script must NOT appear as an official helper script
            (repo / "scratch_test.sh").write_text("#!/bin/sh\n", encoding="utf-8")

            report = inspect_repo.inspect_repository(repo)
            self.assertIn("NAME: billing-api", report)
            self.assertIn("REMOTE_URL: git@github.com:acme/demo.git", report)
            self.assertIn(".sdkmanrc: java=21.0.8-amzn", report)
            self.assertIn("Maven (./mvnw)", report)
            self.assertIn("modules (1): core", report)
            self.assertIn("spotless", report)
            self.assertIn("AGENTS.md", report)
            self.assertIn("`testing` (`.agents/skills/testing/SKILL.md`) — Prefer integration tests", report)
            self.assertIn("run_tests.sh", report)
            self.assertNotIn("scratch_test.sh", report)

    def test_list_candidates_and_node_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repos_root = Path(tmp)
            init_git_repo(
                repos_root / "web-portal",
                {
                    ".nvmrc": "22.11.0\n",
                    "pnpm-lock.yaml": "lockfileVersion: '9.0'\n",
                    "package.json": json.dumps(
                        {"name": "web-portal", "scripts": {"build": "tsc && vite build", "test": "vitest run"}}
                    ),
                },
            )
            (repos_root / "not-a-repo").mkdir()

            resolved = inspect_repo.resolve_repo_path("web-portal", str(repos_root))
            report = inspect_repo.inspect_repository(resolved)
            self.assertIn(".nvmrc: 22.11.0", report)
            self.assertIn("Node.js (package manager: pnpm)", report)
            self.assertIn("script `test`: vitest run", report)

    def test_plugin_installs_via_setup(self) -> None:
        sys.path.insert(0, str(ROOT / "builder"))
        import setup

        with tempfile.TemporaryDirectory() as tmp:
            temp_root = Path(tmp)
            rc = setup.main(["--catalog", str(ROOT / "catalog"), "add", "repo-catalog"], root=temp_root)
            self.assertEqual(rc, 0)
            self.assertTrue((temp_root / ".agents/skills/repo-catalog/SKILL.md").is_file())
            self.assertTrue((temp_root / ".agents/skills/repo-catalog/scripts/inspect_repo.py").is_file())
            agents_md = (temp_root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("skill `repo-catalog`", agents_md)
            self.assertIn("`repos.md`", agents_md)


if __name__ == "__main__":
    unittest.main()
