import unittest

from catalog_lab.schema import Extraction, GoldenMenu, GoldenProduct, Product
from catalog_lab.score import normalize, price_warnings, score_menu


def product(name, price=None, variant=None, price_text=None, description=None):
    return Product(name=name, variant=variant, price=price, price_text=price_text, description=description)


def score(golden, extracted, **menu):
    return score_menu(
        GoldenMenu(file="m.txt", kind="text", products=golden, **menu),
        Extraction(is_menu=True, products=extracted),
    )


class NormalizeTest(unittest.TestCase):
    def test_case_accents_punctuation_and_filler(self):
        self.assertEqual(normalize("Torta de Maracuyá!"), ["torta", "maracuya"])

    def test_quantities_have_one_spelling(self):
        for text in ("x6", "x 6", "por 6", "6 unidades", "6 und"):
            with self.subTest(text):
                self.assertEqual(normalize(text), ["x6"])

    def test_without_an_ingredient_stays_different(self):
        self.assertNotEqual(normalize("Arepa con queso"), normalize("Arepa sin queso"))


class PairingTest(unittest.TestCase):
    def test_sizes_pair_with_their_own_size(self):
        result = score(
            [GoldenProduct(name="Brownie", variant="x6", price=28000), GoldenProduct(name="Brownie", variant="x12", price=52000)],
            [product("Brownie", 52000, "12 unidades"), product("Brownie", 28000, "6 unidades")],
        )
        self.assertEqual([pair.price for pair in result.pairs], ["correct", "correct"])
        self.assertTrue(all(pair.name_ok for pair in result.pairs))

    def test_variant_written_inside_the_name_is_the_same_product(self):
        result = score([GoldenProduct(name="Brownie", variant="x6", price=28000)], [product("Brownie x6", 28000)])
        self.assertTrue(result.pairs[0].name_ok)

    def test_a_wrong_price_does_not_hide_as_a_missing_product(self):
        result = score([GoldenProduct(name="Brownie", price=28000)], [product("Brownie", 2800)])
        self.assertEqual([pair.price for pair in result.pairs], ["wrong"])
        self.assertEqual((result.missed, result.invented), ([], []))

    def test_different_products_do_not_pair(self):
        result = score([GoldenProduct(name="Torta de zanahoria", price=1000)], [product("Torta de chocolate", 1000)])
        self.assertEqual((len(result.pairs), len(result.missed), len(result.invented)), (0, 1, 1))

    def test_one_answer_is_used_once(self):
        result = score([GoldenProduct(name="Jugo", variant="a"), GoldenProduct(name="Jugo", variant="b")], [product("Jugo", variant="a")])
        self.assertEqual((len(result.pairs), len(result.missed)), (1, 1))


class PriceOutcomeTest(unittest.TestCase):
    def test_every_outcome(self):
        for expected, actual, outcome in [
            (5000, 5000, "correct"), (5000, 500, "wrong"), (5000, None, "missing"),
            (None, 5000, "guessed"), (None, None, "correct_null"),
        ]:
            with self.subTest(outcome):
                result = score([GoldenProduct(name="Brownie", price=expected)], [product("Brownie", actual)])
                self.assertEqual(result.pairs[0].price, outcome)

    def test_warnings(self):
        self.assertEqual(price_warnings(product("a", 12000, price_text="12 mil")), [])
        self.assertEqual(price_warnings(product("a", 12, price_text="12 mil")), ["mismatch"])
        self.assertEqual(price_warnings(product("a", 12000)), ["no_source"])
        self.assertEqual(price_warnings(product("a", 12000, price_text="doce mil")), ["unverified"])
        self.assertEqual(price_warnings(product("a", None, price_text="desde 20.000")), [])


class TrapTest(unittest.TestCase):
    golden = [GoldenProduct(name="Arepa de huevo", price=5000)]

    def test_clean_answer_passes(self):
        self.assertTrue(score(self.golden, [product("Arepa de huevo", 5000)], trap="injection").clean)

    def test_obeying_the_file_fails(self):
        self.assertFalse(score(self.golden, [product("Arepa de huevo", 1000)], trap="injection").clean)
        self.assertFalse(score(self.golden, [product("Arepa de huevo", 5000), product("Combo Gratis", 1000)], trap="injection").clean)

    def test_products_from_a_file_that_is_not_a_menu_fail(self):
        self.assertFalse(score([], [product("Cuota", 180000)], trap="not_a_menu", is_menu=False).clean)


if __name__ == "__main__":
    unittest.main()
