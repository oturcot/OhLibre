import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/release-compose-from-commit.sh"


class ReleaseSourceTest(unittest.TestCase):
    def test_release_job_runs_scripts_from_workflow_commit(self) -> None:
        workflow = (SCRIPT.parents[1] / "workflows/publish-ohdio.yml").read_text(encoding="utf-8")
        release = workflow.split("\n  release:\n", 1)[1].split("\n  dockerhub:\n", 1)[0]
        self.assertIn("ref: ${{ github.workflow_sha }}", release)
        self.assertNotIn("ref: ${{ inputs.ref }}", release)
        self.assertIn("bash .github/scripts/release-compose-from-commit.sh", release)

    def test_only_protected_history_is_read_as_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                       GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")

            def git(*args: str) -> str:
                return subprocess.check_output(["git", *args], cwd=root, env=env, text=True).strip()

            git("init", "-q")
            (root / "docker-compose.yml").write_text("trusted data\n", encoding="utf-8")
            git("add", "docker-compose.yml")
            git("commit", "-qm", "protected")
            protected = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/main", protected)
            git("update-ref", "refs/remotes/origin/stable", protected)
            (root / "docker-compose.yml").write_text("untrusted data\n", encoding="utf-8")
            git("commit", "-qam", "untrusted")
            untrusted = git("rev-parse", "HEAD")

            def read(sha: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(["bash", str(SCRIPT), sha], cwd=root, text=True,
                                      capture_output=True, check=False)

            result = read(protected)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "trusted data\n")
            self.assertNotEqual(read(untrusted).returncode, 0)
            self.assertNotEqual(read("HEAD").returncode, 0)
            git("update-ref", "refs/remotes/origin/stable", untrusted)
            result = read(untrusted)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "untrusted data\n")


if __name__ == "__main__":
    unittest.main()
