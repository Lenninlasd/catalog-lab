"""Calls a model through Claude Code (`claude -p`), which spends the limits of a Claude plan instead of API credits.

It takes the request of `messages.create` and returns the fields `extract` reads, so nothing else knows the difference.
What cannot be made equal is in SPEC.md, "Two ways to call".
"""

import json
import os
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from types import SimpleNamespace
from typing import Any

from catalog_lab.extract import AttemptFailed, CallModel

TIMEOUT_SECONDS = 1800

# Only the login may come from this shell. An API key or a cloud provider would be billed, and a setting could change
# the answer.
_LOGIN = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"}
_ENVIRONMENT = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1",  # The score belongs to the model asked for.
    "CLAUDE_CODE_MAX_RETRIES": "2",  # Of failed requests, as in the SDK.
    "DISABLE_PROMPT_CACHING": "1",  # The API call does not cache either.
    "MAX_STRUCTURED_OUTPUT_RETRIES": "1",  # An invalid answer is a failed attempt, not a second chance.
}
# The next call would fail in the same way.
_FATAL = {
    "account_on_hold", "authentication_failed", "billing_error", "model_not_found", "oauth_org_not_allowed", "rate_limit",
}


class ClaudeCodeUnavailable(Exception):
    """Claude Code cannot be used with the plan, so there is no point in calling it again."""


def make_claude_code_call(popen: Callable[..., Any] = subprocess.Popen) -> CallModel:
    # The fields are named one by one, so a new one in `build_request` breaks here instead of being ignored.
    def call(*, model: str, max_tokens: int, system: str, messages: list[dict], output_config: dict) -> Any:
        command = [
            "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--model", model, "--effort", output_config["effort"],
            "--system-prompt", system, "--json-schema", json.dumps(output_config["format"]["schema"]),
            "--tools", "", "--strict-mcp-config", "--safe-mode", "--restricted", "--disable-slash-commands",
            "--no-session-persistence",
        ]
        environment = {k: v for k, v in os.environ.items() if k in _LOGIN or not k.startswith(("ANTHROPIC", "CLAUDE"))}
        environment |= _ENVIRONMENT | {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(max_tokens)}

        # The file goes inside the message, as in the API: Claude Code never sees its path. The empty folder keeps it
        # away from this project.
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stderr:
            for message in messages:
                stdin.write(json.dumps({"type": "user", "message": message, "parent_tool_use_id": None}).encode() + b"\n")
            stdin.seek(0)
            try:
                process = popen(command, stdin=stdin, stdout=subprocess.PIPE, stderr=stderr, env=environment, cwd=folder,
                                text=True, encoding="utf-8")
            except FileNotFoundError as error:
                raise ClaudeCodeUnavailable("`claude` is not installed or not in PATH.") from error
            timer = threading.Timer(TIMEOUT_SECONDS, process.kill)
            timer.start()
            try:
                answer = read_answer(process.stdout)
            finally:
                timer.cancel()
                _stop(process)
            if answer is None:
                stderr.seek(0)
                reason = stderr.read().decode("utf-8", "replace").strip()[:300]
                raise ClaudeCodeUnavailable(f"Claude Code did not start. {reason}")
            return answer

    return call


def read_answer(lines: Iterable[str]) -> Any | None:
    """The answer in the events Claude Code prints, with the fields of an API answer. None if it never started."""
    answer = SimpleNamespace(
        model="", stop_reason=None, content=[], usage=SimpleNamespace(input_tokens=0, output_tokens=0)
    )
    started = False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        match event.get("type"):
            case "system" if event.get("subtype") == "init":
                started = True
                if (source := event.get("apiKeySource")) != "none":
                    raise ClaudeCodeUnavailable(f"Claude Code would bill an API key ({source}) instead of using the plan.")
            case "rate_limit_event":
                if event["rate_limit_info"].get("isUsingOverage"):
                    raise ClaudeCodeUnavailable("The limit of the plan is used up, and calls are billed as extra usage.")
            case "stream_event":
                if _read_stream(event["event"], answer):
                    return answer
            case "assistant" if event.get("error") in _FATAL:
                raise ClaudeCodeUnavailable(f"{event['error']}: {_text(event['message'])}")
            case "result":
                output = event.get("structured_output")
                if event.get("is_error") or output is None:
                    reason = event.get("errors") or event.get("result")
                    raise AttemptFailed(f"Claude Code gave no valid answer: {reason}"[:500], answer)
                answer.stop_reason = "end_turn"
                answer.content = [SimpleNamespace(type="text", text=json.dumps(output, ensure_ascii=False))]
                return answer
    if started:
        raise AttemptFailed(f"Claude Code ended with no answer, or took more than {TIMEOUT_SECONDS} s", answer)
    return None


def _read_stream(part: dict, answer: Any) -> bool:
    """Adds one event of the API to the answer. True when the answer ends there."""
    if part["type"] == "message_start":
        message = part["message"]
        if answer.model not in ("", message["model"]):
            raise AttemptFailed(f"both {answer.model} and {message['model']} answered", answer)
        answer.model = message["model"]
        for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            answer.usage.input_tokens += message["usage"].get(name) or 0
    elif part["type"] == "message_delta":
        answer.usage.output_tokens += part["usage"]["output_tokens"]
        # After these two Claude Code would ask the model to go on. The API call ends here, so this one does too.
        if part["delta"]["stop_reason"] in ("refusal", "max_tokens"):
            answer.stop_reason = part["delta"]["stop_reason"]
            return True
    return False


def _text(message: dict) -> str:
    return " ".join(block["text"] for block in message["content"] if block.get("type") == "text")[:300]


def _stop(process: Any) -> None:
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()


def version() -> str:
    try:
        return subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
