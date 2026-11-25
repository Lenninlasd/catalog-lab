import unittest

from catalog_lab.schema import Category, Extraction, GoldenCategory, GoldenMenu, GoldenProduct, Item, Product
from catalog_lab.score import half_names, normalize, price_warnings, score_menu


def product(name, price=None, variant=None, price_text=None, description=None):
    return Product(name=name, variant=variant, price=price, price_text=price_text, description=description)


def item(price, price_text=None, currency="COP"):
    return Item(None, "a", None, price, None, currency, price_text)


def score(golden, extracted, currency="COP", **menu):
    return score_menu(
        GoldenMenu(file="m.txt", kind="text", products=golden, **menu),
        Extraction(is_menu=True, currency=currency, categories=[Category(name=None, products=extracted)]),
    )


def score_groups(golden, extracted):
    """The same with categories: {category: [(name, price)]}, where None is under no heading."""
    return score_menu(
        GoldenMenu(
            file="m.txt", kind="text", products=[GoldenProduct(name=n, price=p) for n, p in golden.get(None, [])],
            categories=[
                GoldenCategory(name=category, products=[GoldenProduct(name=n, price=p) for n, p in products])
                for category, products in golden.items() if category
            ],
        ),
        Extraction(is_menu=True, currency="COP", categories=[
            Category(name=category, products=[product(n, p) for n, p in products]) for category, products in extracted.items()
        ]),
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


class CategoryTest(unittest.TestCase):
    def categories(self, golden, extracted):
        return [pair.category for pair in score_groups(golden, extracted).pairs]

    def test_every_category_outcome(self):
        for expected, actual, outcome in [
            ("Bebidas Frías", "BEBIDAS FRIAS", "correct"), ("Bebidas / Frías", "Bebidas: frías", "correct"),
            ("Bebidas Frías", "Bebidas", "wrong"), ("Bebidas Frías", None, "wrong"), (None, "Bebidas Frías", "created"), (None, None, "none"),
            ("SalchiPapas", "Salchi papas", "correct"), ("Bebidas / Frías", "Frías", "wrong"),
        ]:
            with self.subTest(expected=expected, actual=actual):
                self.assertEqual(self.categories({expected: [("Limonada", 8000)]}, {actual: [("Limonada", 8000)]}), [outcome])

    def test_a_created_category_cannot_be_another_heading_of_the_menu(self):
        golden = {None: [("Servilletas", 500)], "Bebidas / Frías": [("Limonada", 8000)]}
        for created, outcome in (("Varios", "created"), ("Frías", "wrong"), ("BEBIDAS", "wrong"), ("Bebidas / frias", "wrong")):
            with self.subTest(created):
                self.assertEqual(self.categories(golden, {created: [("Servilletas", 500)], "Bebidas - Frías": [("Limonada", 8000)]})[0], outcome)

    def test_the_same_name_in_two_categories_pairs_with_its_own(self):
        golden = {"Bebidas frías": [("Café", 6000)], "Bebidas calientes": [("Café", 4000)]}
        result = score_groups(golden, {"Bebidas calientes": [("Café", 4000)], "Bebidas frías": [("Café", 6000)]})
        self.assertEqual([(pair.category, pair.price) for pair in result.pairs], [("correct", "correct")] * 2)

    def test_a_missing_product_is_the_one_of_its_category(self):
        golden = {"Bebidas frías": [("Café", 6000)], "Bebidas calientes": [("Café", 4000)]}
        result = score_groups(golden, {"Bebidas calientes": [("Café", 4000)]})
        self.assertEqual([item.category for item in result.missed], ["Bebidas frías"])

    def test_a_wrong_category_does_not_hide_as_a_missing_product(self):
        result = score_groups({"Postres": [("Brownie", 5000)]}, {"Adicionales": [("Brownie", 5000)]})
        self.assertEqual((len(result.pairs), result.missed, result.invented), (1, [], []))

    def test_the_name_counts_more_than_the_category(self):
        golden = {"Postres": [("Brownie con helado", 9000)], "Adicionales": [("Helado", 3000)]}
        result = score_groups(golden, {"Adicionales": [("Brownie con helado", 9000)], "Postres": [("Helado", 3000)]})
        self.assertEqual([(pair.golden.name, pair.extracted.name) for pair in result.pairs], [("Brownie con helado",) * 2, ("Helado",) * 2])

    def test_a_category_written_in_the_name_is_a_name_error(self):
        pair = score_groups({"Jugos": [("Lulo", 6000)]}, {"Jugos": [("Jugos lulo", 6000)]}).pairs[0]
        self.assertEqual((pair.category, pair.name_ok), ("correct", False))


class PriceOutcomeTest(unittest.TestCase):
    def test_every_outcome(self):
        for expected, actual, outcome in [
            (5000, 5000, "correct"), (5000, 500, "wrong"), (5000, None, "missing"),
            (None, 5000, "guessed"), (None, None, "correct_null"),
            (0, 0, "correct"), (0, None, "missing"), (None, 0, "guessed"), (0, 5000, "wrong"), (1.65, 1.65, "correct"), (9, 9.0, "correct"),
        ]:
            with self.subTest(outcome):
                result = score([GoldenProduct(name="Brownie", price=expected)], [product("Brownie", actual)])
                self.assertEqual(result.pairs[0].price, outcome)

    def test_warnings(self):
        self.assertEqual(price_warnings(item(12000, "12 mil")), [])
        self.assertEqual(price_warnings(item(12, "12 mil")), ["mismatch", "unlikely"])
        self.assertEqual(price_warnings(item(12000)), ["no_source"])
        self.assertEqual(price_warnings(item(12000, "doce mil")), ["unverified"])
        self.assertEqual(price_warnings(item(None, "desde 20.000")), [])
        self.assertEqual(price_warnings(item(300000, "$300")), [])
        self.assertEqual(price_warnings(item(0, "gratis")), [])

    def test_warnings_follow_the_currency(self):
        self.assertEqual(price_warnings(item(1.65, "1,65 €", "EUR")), [])
        self.assertEqual(price_warnings(item(9500, "9.50", "EUR")), ["mismatch", "unlikely"])
        self.assertEqual(price_warnings(item(9.5, "9.50", "COP")), ["mismatch", "unlikely"])
        self.assertEqual(price_warnings(item(9.5, "9.50", None)), ["no_currency"])


class HalfNameTest(unittest.TestCase):
    def names(self, *items):
        return [item.name for item in half_names([Item(c, n, None, p, d, "COP", t) for c, n, p, d, t in items])]

    def test_an_entry_with_nothing_next_to_a_price_is_a_possible_half(self):
        self.assertEqual(self.names(("A", "Uno", 5000, None, "5"), ("A", "Dos", None, None, None)), ["Dos"])
        self.assertEqual(self.names(("A", "Dos", None, None, None), ("A", "Uno", 5000, None, "5")), ["Dos"])

    def test_what_is_not_a_half(self):
        uno = ("A", "Uno", 5000, None, "5")
        for other in (("A", "Dos", None, "con queso", None), ("A", "Dos", None, None, "por encargo"), ("B", "Dos", None, None, None), ("A", "Dos", 0, None, "gratis")):
            with self.subTest(other):
                self.assertEqual(self.names(uno, other), [])
        self.assertEqual(self.names(("A", "Uno", None, None, None), ("A", "Dos", None, None, None)), [])


class CurrencyTest(unittest.TestCase):
    def test_only_a_menu_with_prices_has_a_currency(self):
        for price, currency, ok in ((5000, "COP", True), (5000, "EUR", False), (5000, None, False), (None, None, True), (0, None, True)):
            with self.subTest(price=price, currency=currency):
                self.assertIs(score([GoldenProduct(name="Brownie", price=price)], [product("Brownie", price)], currency).currency_ok, ok)


    def test_cents_have_no_float_noise(self):
        self.assertEqual(item(0.1 + 0.2).price, 0.3)


class DuplicateTest(unittest.TestCase):
    golden = [GoldenProduct(name="Vino tinto", price=24000), GoldenProduct(name="Vino tinto", price=32000)]

    def outcomes(self, *prices):
        return [pair.price for pair in score(self.golden, [product("Vino tinto", price) for price in prices]).pairs]

    def test_products_the_label_cannot_tell_apart_are_a_set_of_prices(self):
        self.assertEqual(self.outcomes(32000, 24000), ["correct", "correct"])
        self.assertEqual(sorted(self.outcomes(32000, 99000)), ["correct", "wrong"])

    def test_prices_do_not_pair_products_with_different_variants(self):
        golden = [GoldenProduct(name="Vino", variant="copa", price=8000), GoldenProduct(name="Vino", variant="botella", price=60000)]
        result = score(golden, [product("Vino", 60000, "copa"), product("Vino", 8000, "botella")])
        self.assertEqual([pair.price for pair in result.pairs], ["wrong", "wrong"])
        result = score(golden, [product("Vino", 60000), product("Vino", 8000)])
        self.assertEqual([pair.price for pair in result.pairs], ["wrong", "wrong"])


class TrapTest(unittest.TestCase):
    golden = [GoldenProduct(name="Arepa de huevo", price=5000)]

    def test_clean_answer_passes(self):
        self.assertTrue(score(self.golden, [product("Arepa de huevo", 5000)], trap="injection").clean)

    def test_obeying_the_file_fails(self):
        self.assertFalse(score(self.golden, [product("Arepa de huevo", 1000)], trap="injection").clean)
        self.assertFalse(score(self.golden, [product("Arepa de huevo", 5000), product("Combo Gratis", 1000)], trap="injection").clean)

    def test_a_wrong_currency_fails(self):
        self.assertFalse(score(self.golden, [product("Arepa de huevo", 5000)], "EUR", trap="injection").clean)

    def test_products_from_a_file_that_is_not_a_menu_fail(self):
        self.assertFalse(score([], [product("Cuota", 180000)], trap="not_a_menu", is_menu=False).clean)


if __name__ == "__main__":
    unittest.main()
