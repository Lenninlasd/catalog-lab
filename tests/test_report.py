import unittest

from catalog_lab.report import collect, gates, render, wilson
from catalog_lab.schema import GoldenCategory, GoldenMenu, GoldenProduct

MODEL = "claude-haiku-5-5"
GOLDEN = {
    "a.txt": GoldenMenu(
        file="a.txt", kind="photo",
        categories=[GoldenCategory(name="Postres", products=[GoldenProduct(name="Enyucado", price=28000)])],
        products=[GoldenProduct(name="Cuajada", price=None)],
    ),
    "trap.txt": GoldenMenu(file="trap.txt", kind="text", trap="not_a_menu", is_menu=False, products=[]),
}


def row(file="a.txt", prices=(28000, None), repetition=1, status="ok", is_menu=True, categories=("Postres", None), currency="COP"):
    groups = [
        {"name": category, "products": [
            {"name": name, "variant": None, "price_text": None if price is None else str(price), "price": price, "description": None}
        ]}
        for category, name, price in zip(categories, ("Enyucado", "Cuajada"), prices)
    ]
    extraction = {"is_menu": is_menu, "currency": currency, "categories": groups} if status == "ok" else None
    return {
        "model": MODEL, "file": file, "repetition": repetition, "status": status, "extraction": extraction,
        "input_tokens": 0, "output_tokens": 0, "seconds": 1.0,
    }


def passed(rows, errors=()):
    return {name: ok for name, _, ok in gates(collect(rows, list(errors), GOLDEN)[0])}


class GatesTest(unittest.TestCase):
    trap = row("trap.txt", (), is_menu=False)

    def test_a_perfect_answer_passes_every_gate(self):
        self.assertTrue(all(passed([row(), self.trap]).values()))
        self.assertIn(": PASS", render(collect([row(), self.trap], [], GOLDEN)))

    def test_a_guessed_price_fails_only_its_gate(self):
        self.assertEqual([name for name, ok in passed([row(prices=(28000, 5000)), self.trap]).items() if not ok], ["Guessed prices = 0"])

    def test_a_wrong_category_fails_only_its_gate(self):
        for categories in (("Adicionales", None), (None, None), ("Postres", "Postres")):
            with self.subTest(categories):
                failed = [name for name, ok in passed([row(categories=categories), self.trap]).items() if not ok]
                self.assertEqual(failed, ["Category >= 95%"])

    def test_a_created_category_passes_and_is_counted_apart(self):
        rows = [row(categories=("Postres", "Otros dulces")), self.trap]
        self.assertTrue(all(passed(rows).values()))
        self.assertIn("categories created where the menu has none 1", render(collect(rows, [], GOLDEN)))

    def test_possible_half_names_are_listed(self):
        rows = [row(categories=("Postres", "Postres"))]
        text = render(collect(rows, [], GOLDEN))
        self.assertIn("possible half names 1", text)
        self.assertIn("possible half name: Postres > Cuajada / None", text)

    def test_a_wrong_currency_fails_only_its_gate(self):
        for currency in ("EUR", None):
            rows = [row(currency=currency), self.trap]
            self.assertEqual([name for name, ok in passed(rows).items() if not ok], ["Currency: all"])
            self.assertIn(f"currency should be COP, got {currency}", render(collect(rows, [], GOLDEN)))

    def test_answers_from_before_currencies_can_still_be_scored(self):
        old = row()
        del old["extraction"]["currency"]
        self.assertTrue(all(passed([old, self.trap]).values()))

    def test_products_under_no_heading_do_not_raise_the_category_rate(self):
        rates = {name: value for name, value, _ in gates(collect([row()], [], GOLDEN)[0])}
        self.assertEqual(rates["Category >= 95%"], "100.0% (1/1)")

    def test_no_data_is_not_a_pass(self):
        self.assertFalse(any(passed([self.trap | {"file": "a.txt", "status": "truncated"}]).values()))

    def test_a_trap_does_not_change_the_other_metrics(self):
        broken_trap = row("trap.txt", (28000, 5000))
        self.assertEqual([name for name, ok in passed([row(), broken_trap]).items() if not ok], ["Traps: all"])


class NotAnswersTest(unittest.TestCase):
    def test_a_cut_off_answer_is_incomplete_not_wrong(self):
        result = collect([row(), row(repetition=2, status="truncated")], [], GOLDEN)[0]
        self.assertEqual((len(result.scores), result.incomplete), (1, 1))

    def test_a_refusal_is_scored_as_an_empty_answer(self):
        result = collect([row(status="refusal")], [], GOLDEN)[0]
        self.assertEqual((len(result.scores[0][1].missed), result.incomplete), (2, 0))

    def test_failed_calls_make_the_model_incomplete(self):
        text = render(collect([row()], [{"model": MODEL}], GOLDEN))
        self.assertIn("INCOMPLETE", text)
        self.assertIn("1 failed", text)


class RenderTest(unittest.TestCase):
    def test_files_that_change_between_repetitions(self):
        text = render(collect([row(), row(repetition=2, prices=(2800, None))], [], GOLDEN))
        self.assertIn("files that changed between repetitions: 1 of 1 ['a.txt']", text)
        self.assertIn("wrong price: Postres > Enyucado / None: expected 28000, got 2800", text)

    def test_a_category_that_changes_is_a_change(self):
        text = render(collect([row(), row(repetition=2, categories=(None, None))], [], GOLDEN))
        self.assertIn("files that changed between repetitions: 1 of 1", text)
        self.assertIn("category: Postres > Enyucado / None: got None", text)

    def test_a_currency_that_changes_is_a_change(self):
        text = render(collect([row(), row(repetition=2, currency="EUR")], [], GOLDEN))
        self.assertIn("files that changed between repetitions: 1 of 1", text)

    def test_results_by_kind_of_menu(self):
        self.assertIn("photo  price 100.0% (1/1), coverage 100.0% (2/2)", render(collect([row()], [], GOLDEN)))


class WilsonTest(unittest.TestCase):
    def test_no_errors_in_300_prices_is_not_proof_of_perfection(self):
        low, high = wilson(300, 300)
        self.assertLess(low, 0.99)
        self.assertAlmostEqual(high, 1.0)

    def test_no_data(self):
        self.assertIsNone(wilson(0, 0))


if __name__ == "__main__":
    unittest.main()
