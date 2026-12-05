import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import github_actions


# Helpers
def parse_outputs(text):
    values = {}
    lines = iter(text.splitlines())
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and "<<" not in key:
            values[key] = value
            continue
        key, _, delimiter = line.partition("<<")
        collected = []
        for inner in lines:
            if inner == delimiter:
                break
            collected.append(inner)
        values[key] = "\n".join(collected)
    return values


# Outputs
class OutputLinesTests(unittest.TestCase):
    def test_writes_single_line_values_as_key_value(self):
        self.assertEqual(github_actions.output_lines({"version": "1.2.0", "exists": "false", "empty": ""}), "version=1.2.0\nexists=false\nempty=\n")

    def test_converts_values_to_text(self):
        self.assertEqual(github_actions.output_lines({"deb": Path("dist/app.deb")}), f"deb={Path('dist/app.deb')}\n")

    def test_uses_delimiter_for_multi_line_values(self):
        text = github_actions.output_lines({"notes": "first\nsecond", "tag": "v1.0.0"})
        first_line = text.splitlines()[0]
        self.assertTrue(first_line.startswith("notes<<ghadelimiter_"))
        self.assertEqual(parse_outputs(text), {"notes": "first\nsecond", "tag": "v1.0.0"})

    def test_line_break_cannot_inject_another_output(self):
        text = github_actions.output_lines({"homepage-url": "https://example.com\nexists=true"})
        self.assertEqual(parse_outputs(text), {"homepage-url": "https://example.com\nexists=true"})

    def test_uses_new_delimiter_for_each_value(self):
        text = github_actions.output_lines({"a": "1\n2", "b": "3\n4"})
        delimiters = [line.partition("<<")[2] for line in text.splitlines() if "<<" in line]
        self.assertEqual(len(set(delimiters)), 2)


class WriteOutputsTests(unittest.TestCase):
    def test_appends_to_github_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.txt"
            path.write_text("earlier=1\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(path)}):
                github_actions.write_outputs({"archive": "dist/App.zip"})
            self.assertEqual(path.read_text(encoding="utf-8"), "earlier=1\narchive=dist/App.zip\n")

    def test_does_nothing_without_github_output(self):
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": ""}), mock.patch("builtins.open") as opened:
            github_actions.write_outputs({"archive": "dist/App.zip"})
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
