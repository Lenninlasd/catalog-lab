import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from catalog_lab.dataset import Case
from catalog_lab.extract import AttemptFailed, build_request, cost_usd, extract, make_client_call
from catalog_lab.schema import GoldenMenu

MODEL = "claude-haiku-5-5"
PRODUCT = {"name": "Enyucado", "variant": None, "price_text": "9 mil", "price": 9000, "description": None}
ANSWER = {"is_menu": True, "currency": "COP", "categories": [{"name": "Postres", "products": [PRODUCT]}]}


def response(text=None, stop_reason="end_turn", model=MODEL):
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=json.dumps(ANSWER) if text is None else text)]
    return SimpleNamespace(model=model, stop_reason=stop_reason, content=blocks, usage=SimpleNamespace(input_tokens=10, output_tokens=20))


class ExtractTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def case(self, name="secret-name.txt", content=b"Enyucado 9 mil"):
        path = self.folder / name
        path.write_bytes(content)
        return Case(path, GoldenMenu(file=name, kind="text", products=[]))

    def run_with(self, answer):
        return extract(self.case(), MODEL, "medium", lambda **_: answer)

    def test_good_answer(self):
        attempt = self.run_with(response())
        self.assertEqual((attempt.status, attempt.extraction.items[0].price, attempt.extraction.items[0].category), ("ok", 9000, "Postres"))

    def test_prices_can_have_cents_and_be_free(self):
        for price in (1.65, 0, 12000):
            products = [ANSWER["categories"][0]["products"][0] | {"price": price}]
            answer = ANSWER | {"currency": "EUR", "categories": [{"name": None, "products": products}]}
            item = self.run_with(response(json.dumps(answer))).extraction.items[0]
            self.assertEqual((item.price, item.currency), (price, "EUR"))

    def test_another_currency_is_a_failed_attempt(self):
        with self.assertRaises(AttemptFailed):
            self.run_with(response(json.dumps(ANSWER | {"currency": "USD"})))

    def test_refusal_and_cut_off_answers_have_their_own_status(self):
        self.assertEqual(self.run_with(response("", "refusal")).status, "refusal")
        self.assertEqual(self.run_with(response('{"is_me', "max_tokens")).status, "truncated")

    def test_broken_answers_are_failed_attempts_and_keep_their_cost(self):
        for bad in (response("{}"), response("not json"), response(stop_reason="pause_turn"), response(model="claude-opus-5-5")):
            with self.subTest(bad), self.assertRaises(AttemptFailed) as caught:
                self.run_with(bad)
            self.assertEqual((caught.exception.input_tokens, caught.exception.output_tokens), (10, 20))

    def test_the_request_holds_neither_the_file_name_nor_the_label(self):
        self.assertNotIn("secret-name", json.dumps(build_request(self.case(), MODEL, "medium")))

    def test_file_blocks(self):
        for name, kind in (("a.pdf", "document"), ("a.JPG", "image"), ("a.txt", "text")):
            with self.subTest(name):
                block = build_request(self.case(name), MODEL, "medium")["messages"][0]["content"][0]
                self.assertEqual(block["type"], kind)

    def test_every_object_of_the_schema_is_closed(self):
        schema = build_request(self.case(), MODEL, "medium")["output_config"]["format"]["schema"]
        for part in (schema, *schema["$defs"].values()):
            self.assertIs(part["additionalProperties"], False)
            self.assertEqual(set(part["required"]), set(part["properties"]))

    def test_the_api_call_streams_and_gives_the_whole_answer(self):
        with mock.patch("anthropic.Anthropic") as client:
            stream = client.return_value.messages.stream
            stream.return_value.__enter__.return_value.get_final_message.return_value = response()
            attempt = extract(self.case(), MODEL, "medium", make_client_call())
        stream.assert_called_once_with(**build_request(self.case(), MODEL, "medium"))
        self.assertEqual((attempt.status, stream.call_args.kwargs["max_tokens"]), ("ok", 64_000))

    def test_cost(self):
        self.assertAlmostEqual(cost_usd("claude-opus-5-5", 30_000, 10_000), 0.32)
        self.assertAlmostEqual(cost_usd(MODEL, 30_000, 10_000), 0.008)
        self.assertAlmostEqual(cost_usd(MODEL, 200_000, 0), 0.10)


if __name__ == "__main__":
    unittest.main()
