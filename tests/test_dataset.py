import json
import tempfile
import unittest
from pathlib import Path

from catalog_lab.dataset import doubts, load_cases


class LoadCasesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        (self.data / "menus").mkdir()
        (self.data / "golden").mkdir()

    def add(self, file="a.txt", menu=True, **golden):
        if menu:
            (self.data / "menus" / file).write_text("menu", encoding="utf-8")
        label = {"file": file, "kind": "text", "products": [{"name": "Enyucado", "price": 28000}]} | golden
        (self.data / "golden" / f"{file}.json").write_text(json.dumps(label), encoding="utf-8")

    def problems(self):
        return "\n".join(load_cases(self.data)[1])

    def test_a_good_case(self):
        self.add()
        cases, problems = load_cases(self.data)
        self.assertEqual(([case.golden.file for case in cases], problems), (["a.txt"], []))

    def test_label_without_menu_and_menu_without_label(self):
        self.add(menu=False)
        (self.data / "menus" / "b.txt").write_text("menu", encoding="utf-8")
        self.assertIn("menus/a.txt does not exist", self.problems())
        self.assertIn("menus/b.txt: no label", self.problems())

    def test_price_in_thousands_by_mistake(self):
        self.add(products=[{"name": "Enyucado", "price": 28}])
        self.assertIn("whole pesos", self.problems())

    def price_problems(self, currency, price):
        self.add(currency=currency, products=[{"name": "Enyucado", "price": price}])
        return self.problems()

    def test_prices_of_each_currency(self):
        for currency, price in (("EUR", 1.65), ("EUR", 9), ("EUR", 0.1), ("EUR", 0), ("COP", 0), ("COP", 28000), ("COP", None)):
            with self.subTest(currency=currency, price=price):
                self.assertEqual(self.price_problems(currency, price), "")
        for currency, price, problem in (
            ("COP", 28, "whole pesos"), ("COP", 21.75, "Is the menu in euros"), ("EUR", 1.655, "2 decimals"),
            ("EUR", -1, "negative"), ("COP", -1000, "negative"), ("USD", 9, "currency"),
        ):
            with self.subTest(currency=currency, price=price):
                self.assertIn(problem, self.price_problems(currency, price))

    def test_the_same_product_with_another_price_is_a_doubt(self):
        self.add(currency="EUR", products=[{"name": "Vino", "price": 24}, {"name": "Vino", "price": 32}])
        cases, problems = load_cases(self.data)
        self.assertEqual((problems, doubts(cases[0].golden)), ([], ["Vino / None: 2 times with different prices"]))

    def test_unlikely_prices_are_doubts(self):
        for currency, price, expected in (("COP", 500, 1), ("COP", 0, 0), ("COP", 2000, 0), ("EUR", 600, 1), ("EUR", 78, 0)):
            with self.subTest(currency=currency, price=price):
                self.price_problems(currency, price)
                self.assertEqual(len(doubts(load_cases(self.data)[0][0].golden)), expected)

    def test_misspelled_field(self):
        self.add(products=[{"name": "Enyucado", "precio": 28000}])
        self.assertIn("precio", self.problems())

    def test_product_labelled_twice(self):
        self.add(products=[{"name": "Enyucado", "variant": "x6"}, {"name": "enyucado", "variant": "6 unidades"}])
        self.assertIn("labelled twice", self.problems())

    def test_the_same_product_in_two_categories_is_not_labelled_twice(self):
        cold, hot = ({"name": name, "products": [{"name": "Café", "price": 4000}]} for name in ("Bebidas frías", "Bebidas calientes"))
        self.add(products=[], categories=[cold, hot])
        self.assertEqual(self.problems(), "")
        self.add(products=[], categories=[cold, cold | {"name": "BEBIDAS FRIAS"}])
        self.assertIn("labelled twice", self.problems())

    def test_products_of_every_category_are_checked(self):
        self.add(products=[], categories=[{"name": "Postres", "products": [{"name": "Enyucado", "price": 28}]}])
        self.assertIn("whole pesos", self.problems())

    def test_a_category_needs_a_name_and_products(self):
        self.add(categories=[{"name": " ", "products": [{"name": "Cuajada"}]}, {"name": "Postres", "products": []}])
        self.assertIn("a category has an empty name", self.problems())
        self.assertIn("Postres: a category with no products", self.problems())

    def test_a_label_without_categories_is_still_good(self):
        self.add(products=[{"name": "Enyucado", "price": 28000}])
        self.assertEqual([item.category for item in load_cases(self.data)[0][0].golden.items], [None])

    def test_trap_that_contradicts_itself(self):
        self.add(trap="not_a_menu")
        self.assertIn('must have "is_menu": false', self.problems())

    def test_iphone_photo(self):
        self.add(file="a.HEIC", kind="photo")
        self.assertIn("sips", self.problems())

    def test_the_example_set_is_valid(self):
        examples = Path(__file__).parent.parent / "examples"
        cases, problems = load_cases(examples)
        self.assertEqual((len(cases), problems), (5, []))


if __name__ == "__main__":
    unittest.main()
