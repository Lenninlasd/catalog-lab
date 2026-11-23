import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from catalog_lab.cli import main

EXAMPLES = Path(__file__).parent.parent / "examples"


class CliTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.runs = Path(folder.name)
        self.calls = []

    def call(self, **request):
        self.calls.append(request)
        answer = {"is_menu": True, "products": []}
        return SimpleNamespace(
            model=request["model"], stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(answer))],
            usage=SimpleNamespace(input_tokens=100_000, output_tokens=0),
        )

    def main(self, *argv):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main([*argv, "--data", str(EXAMPLES)], make_call=lambda: self.call)
        return code, output.getvalue()

    def run_cli(self, *argv):
        return self.main("run", "--runs", str(self.runs), *argv)

    def test_check_passes_on_the_examples(self):
        self.assertEqual(self.main("check")[0], 0)

    def test_without_yes_nothing_is_called(self):
        code, output = self.run_cli("--models", "haiku,opus")
        self.assertEqual((code, self.calls, list(self.runs.iterdir())), (0, [], []))
        self.assertIn("6 calls", output)

    def test_an_empty_extractor_fails_and_the_run_can_be_scored_again(self):
        code, output = self.run_cli("--yes", "--repeat", "2")
        self.assertEqual((code, len(self.calls)), (0, 6))
        self.assertIn("claude-haiku-5-5: FAIL", output)
        run_dir = next(self.runs.iterdir())
        self.assertIn("claude-haiku-5-5: FAIL", self.main("report", str(run_dir))[1])
        self.assertEqual(len(self.calls), 6)

    def test_the_budget_stops_the_run(self):
        # Each Opus call costs US$0.40 here.
        code, output = self.run_cli("--yes", "--models", "opus", "--max-usd", "0.5")
        self.assertEqual((code, len(self.calls)), (1, 2))
        self.assertIn("Stopped", output)

    def test_a_failed_call_makes_the_model_incomplete_not_wrong(self):
        good = self.call
        self.call = lambda **request: SimpleNamespace(**vars(good(**request)) | {"stop_reason": "pause_turn"})
        self.assertIn("claude-haiku-5-5: INCOMPLETE", self.run_cli("--yes")[1])
        run_dir = next(self.runs.iterdir())
        self.assertEqual(len((run_dir / "errors.jsonl").read_text().splitlines()), 3)
        self.assertFalse((run_dir / "results.jsonl").exists())

    def test_no_credentials_is_a_clear_message(self):
        def no_credentials(**_):
            raise TypeError("Could not resolve authentication method.")

        self.call = no_credentials
        code, output = self.run_cli("--yes")
        self.assertEqual(code, 1)
        self.assertIn("ANTHROPIC_API_KEY", output)

    def test_unknown_model(self):
        self.assertEqual(self.run_cli("--models", "gpt")[0], 2)


if __name__ == "__main__":
    unittest.main()
