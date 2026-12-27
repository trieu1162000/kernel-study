#!/usr/bin/env python3
"""Focused tests for commit-message validation."""
import importlib.util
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


if __name__ == "__main__":
    unittest.main()
