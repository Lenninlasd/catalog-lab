import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from catalog_lab.claude_code import ClaudeCodeUnavailable, make_claude_code_call, read_answer
from catalog_lab.dataset import Case
from catalog_lab.extract import AttemptFailed, build_request, extract
from catalog_lab.schema import GoldenMenu

MODEL = "claude-haiku-5-5"
PRODUCT = {"name": "Enyucado", "variant": None, "price_text": "9 mil", "price": 9000, "description": None}
ANSWER = {"is_menu": True, "currency": "COP", "categories": [{"name": "Postres", "products": [PRODUCT]}]}


def init(source="none"):
    return {"type": "system", "subtype": "init", "apiKeySource": source}


def turn(stop_reason="tool_use", model=MODEL):
    """The events of one answer of the model, as Claude Code 2.1.319 prints them."""
    usage = {"input_tokens": 100, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 3, "output_tokens": 1}
    return [
        {"type": "stream_event", "event": {"type": "message_start", "message": {"model": model, "usage": usage}}},
        {"type": "stream_event", "event": {"type": "message_delta", "delta": {"stop_reason": stop_reason}, "usage": {"output_tokens": 50}}},
    ]


def result(output=ANSWER, **fields):
    return {"type": "result", "subtype": "success", "is_error": False, "structured_output": output} | fields


def failure(error, text="what happened"):
    message = {"model": "<synthetic>", "content": [{"type": "text", "text": text}]}
    return [{"type": "assistant", "error": error, "message": message}, result(None, is_error=True, result=text)]


def lines(*events):
    return [json.dumps(event) + "\n" for event in events]


class FakeProcess:
    def __init__(self, events):
        self.stdout = io.StringIO("".join(lines(*events)))
        self.stopped = False

    def terminate(self):
        self.stopped = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.stopped = True


class ReadAnswerTest(unittest.TestCase):
    def read(self, *events):
        return read_answer(lines(*events))

    def test_good_answer(self):
        answer = self.read(init(), *turn(), result())
        self.assertEqual((answer.model, answer.stop_reason, json.loads(answer.content[0].text)), (MODEL, "end_turn", ANSWER))
        self.assertEqual((answer.usage.input_tokens, answer.usage.output_tokens), (123, 50))

    def test_every_turn_counts_its_tokens(self):
        # When the model answers with plain text, Claude Code asks it once more to use the schema.
        answer = self.read(init(), *turn("end_turn"), *turn(), result())
        self.assertEqual((answer.usage.input_tokens, answer.usage.output_tokens), (246, 100))

    def test_a_refusal_or_a_cut_ends_there_whatever_claude_code_does_next(self):
        for reason in ("refusal", "max_tokens"):
            with self.subTest(reason):
                answer = self.read(init(), *turn(reason), *turn(), result())
                self.assertEqual((answer.stop_reason, answer.content, answer.usage.output_tokens), (reason, [], 50))

    def test_an_api_key_is_never_used(self):
        for source in ("ANTHROPIC_API_KEY", "apiKeyHelper", "/login managed key", None):
            with self.subTest(source), self.assertRaisesRegex(ClaudeCodeUnavailable, "API key"):
                self.read(init(source), *turn(), result())

    def test_extra_usage_stops_the_run(self):
        def limits(**info):
            return {"type": "rate_limit_event", "rate_limit_info": info}

        self.assertEqual(self.read(init(), limits(status="allowed_warning"), *turn(), result()).stop_reason, "end_turn")
        with self.assertRaisesRegex(ClaudeCodeUnavailable, "extra usage"):
            self.read(init(), limits(status="rejected", isUsingOverage=True), *turn(), result())

    def test_errors_that_will_repeat_stop_the_run(self):
        for error in ("rate_limit", "authentication_failed", "model_not_found", "billing_error"):
            with self.subTest(error), self.assertRaisesRegex(ClaudeCodeUnavailable, f"{error}: what happened"):
                self.read(init(), *failure(error))

    def test_other_errors_are_failed_attempts_and_keep_their_tokens(self):
        invalid = result(None, subtype="error_max_structured_output_retries", is_error=True, errors=["no price"])
        for events in (failure("server_error"), [invalid], [result(None)], [], turn(model="claude-opus-5-5")):
            with self.subTest(events), self.assertRaises(AttemptFailed) as caught:
                self.read(init(), *turn(), *events)
            self.assertEqual((caught.exception.input_tokens, caught.exception.output_tokens), (123, 50))

    def test_lines_that_are_not_json_are_ignored(self):
        self.assertEqual(read_answer(["warning\n", *lines(init(), *turn(), result())]).stop_reason, "end_turn")


class CallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "secret-name.txt"
        self.path.write_text("Enyucado 9 mil", encoding="utf-8")
        self.case = Case(self.path, GoldenMenu(file="secret-name.txt", kind="text", products=[]))
        self.events = [init(), *turn(), result()]

    def popen(self, command, stdin, env, cwd, **_):
        self.command, self.stdin, self.env = command, stdin.read().decode(), env
        self.folder = list(Path(cwd).iterdir())
        self.process = FakeProcess(self.events)
        return self.process

    def extract(self):
        return extract(self.case, MODEL, "low", make_claude_code_call(self.popen))

    def option(self, name):
        return self.command[self.command.index(name) + 1]

    def test_it_gives_what_extract_needs(self):
        attempt = self.extract()
        self.assertEqual((attempt.status, attempt.served_model, attempt.extraction.items[0].price), ("ok", MODEL, 9000))
        self.assertTrue(self.process.stopped)

    def test_another_model_answering_is_a_failed_attempt(self):
        self.events = [init(), *turn(model="claude-opus-5-5"), result()]
        with self.assertRaises(AttemptFailed):
            self.extract()

    def test_it_sends_the_same_request_as_the_api(self):
        self.extract()
        request = build_request(self.case, MODEL, "low")
        self.assertEqual([json.loads(line)["message"] for line in self.stdin.splitlines()], request["messages"])
        self.assertEqual((self.option("--model"), self.option("--effort")), (MODEL, "low"))
        self.assertEqual(self.option("--system-prompt"), request["system"])
        self.assertEqual(json.loads(self.option("--json-schema")), request["output_config"]["format"]["schema"])
        self.assertEqual(self.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"], str(request["max_tokens"]))

    def test_a_field_it_does_not_know_is_an_error(self):
        with self.assertRaises(TypeError):
            make_claude_code_call(self.popen)(**build_request(self.case, MODEL, "low"), temperature=0)

    def test_it_has_no_tools_no_customizations_and_no_file_name(self):
        self.extract()
        self.assertEqual((self.option("--tools"), self.folder), ("", []))
        self.assertLessEqual({"--safe-mode", "--restricted", "--strict-mcp-config", "--no-session-persistence"}, set(self.command))
        self.assertNotIn("secret-name", json.dumps([self.command, self.stdin]))

    def test_one_answer_with_no_second_chance_and_no_cache(self):
        self.extract()
        for name in ("MAX_STRUCTURED_OUTPUT_RETRIES", "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK", "DISABLE_PROMPT_CACHING"):
            self.assertEqual(self.env[name], "1")

    def test_only_the_login_comes_from_the_shell(self):
        shell = {
            "ANTHROPIC_API_KEY": "key", "ANTHROPIC_AUTH_TOKEN": "token", "ANTHROPIC_BASE_URL": "http://x", "CLAUDE_CODE_USE_BEDROCK": "1",
            "CLAUDE_CODE_EFFORT_LEVEL": "max", "CLAUDE_EFFORT": "max", "CLAUDE_CONFIG_DIR": "/login", "PATH": "/bin",
        }
        with mock.patch.dict(os.environ, shell, clear=True):
            self.extract()
        kept = {name for name in shell if name in self.env}
        self.assertEqual(kept, {"CLAUDE_CONFIG_DIR", "PATH"})

    def test_claude_code_that_cannot_start(self):
        self.events = []
        with self.assertRaisesRegex(ClaudeCodeUnavailable, "did not start"):
            self.extract()

        def missing(*_, **__):
            raise FileNotFoundError

        with self.assertRaisesRegex(ClaudeCodeUnavailable, "not installed"):
            extract(self.case, MODEL, "low", make_claude_code_call(missing))


if __name__ == "__main__":
    unittest.main()
