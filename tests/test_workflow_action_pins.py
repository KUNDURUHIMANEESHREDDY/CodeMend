from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.check_workflow_action_pins import find_unpinned_actions


class WorkflowActionPinTests(unittest.TestCase):
    def check(self, content: str) -> list[str]:
        with TemporaryDirectory() as directory:
            workflow_dir = Path(directory)
            (workflow_dir / "ci.yml").write_text(content, encoding="utf-8")
            return find_unpinned_actions(workflow_dir)

    def test_full_commit_sha_is_accepted(self) -> None:
        failures = self.check(
            "jobs:\n  build:\n    steps:\n"
            "      - uses: actions/checkout@"
            "0123456789abcdef0123456789abcdef01234567 # v1\n"
        )
        self.assertEqual([], failures)

    def test_mutable_tag_is_rejected(self) -> None:
        failures = self.check(
            "jobs:\n  build:\n    steps:\n"
            "      - uses: actions/checkout@v7\n"
        )
        self.assertEqual(1, len(failures))
        self.assertIn("full commit SHA", failures[0])

    def test_local_composite_action_is_allowed(self) -> None:
        failures = self.check(
            "jobs:\n  build:\n    steps:\n"
            "      - uses: ./.github/actions/setup\n"
        )
        self.assertEqual([], failures)

    def test_container_digest_is_accepted(self) -> None:
        digest = "a" * 64
        failures = self.check(
            "jobs:\n  build:\n    steps:\n"
            f"      - uses: docker://example.test/tool@sha256:{digest}\n"
        )
        self.assertEqual([], failures)

    def test_container_tag_is_rejected(self) -> None:
        failures = self.check(
            "jobs:\n  build:\n    steps:\n"
            "      - uses: docker://example.test/tool:latest\n"
        )
        self.assertEqual(1, len(failures))


    def test_quoted_full_commit_sha_is_accepted(self) -> None:
        sha = "0123456789abcdef0123456789abcdef01234567"
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                failures = self.check(
                    "jobs:\\n  build:\\n    steps:\\n"
                    f"      - uses: {quote}actions/checkout@{sha}{quote}\\n"
                )
                self.assertEqual([], failures)

    def test_quoted_mutable_tag_is_rejected(self) -> None:
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                failures = self.check(
                    "jobs:\\n  build:\\n    steps:\\n"
                    f"      - uses: {quote}actions/checkout@v7{quote}\\n"
                )
                self.assertEqual(1, len(failures))
                self.assertIn("actions/checkout@v7", failures[0])


if __name__ == "__main__":
    unittest.main()
