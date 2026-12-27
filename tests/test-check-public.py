#!/usr/bin/env python3
"""Focused tests for commit-message validation."""
import importlib.util
import tempfile
import unittest
from pathlib import Path


SPEC = importlib.util.spec_from_file_location(
    "check_public", Path(__file__).with_name("check-public.py")
)
check_public = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_public)


class CheckMessageTests(unittest.TestCase):
    def test_long_generated_trailers_are_allowed(self):
        message = "\n".join(
            [
                "ks: Add full diff review option",
                "",
                "Co-authored-by: copilot-swe-agent[bot] "
                "<198982749+Copilot@users.noreply.github.com>",
                "Agent-Logs-Url: https://example.com/" + "x" * 80,
            ]
        )
        self.assertEqual([], check_public.check_message(message))

    def test_long_prose_body_line_is_rejected(self):
        message = "ks: Add full diff review option\n\n" + "x" * 73
        errors = check_public.check_message(message)
        self.assertEqual(1, len(errors))
        self.assertIn("body line is 73 chars", errors[0])


class CheckBinaryFilesTests(unittest.TestCase):
    def test_pdf_payloads_are_not_scanned_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            path.write_bytes(b"%PDF-1.5\n" + b"Chat" + b"GPT " + b"HP" + b"CC\n\x00")
            self.assertIsNone(check_public.read_public_text(path))

    def test_text_files_are_still_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.md"
            path.write_text("Chat" + "GPT " + "HP" + "CC\n")
            self.assertEqual("Chat" + "GPT " + "HP" + "CC\n", check_public.read_public_text(path))

    def test_git_comment_lines_are_ignored(self):
        message = (
            "studies: Initial commit for zram study\n"
            "\n"
            "Initial commit for zram study.\n"
            "\n"
            "# " + "x" * 90 + "\n"
            "# new file:   studies/zram/cited-paper/example.pdf\n"
        )
        self.assertEqual([], check_public.check_message(message))


if __name__ == "__main__":
    unittest.main()
