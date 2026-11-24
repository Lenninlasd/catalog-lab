import json
import tempfile
import unittest
from pathlib import Path

from catalog_lab.dataset import load_cases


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
        self.assertEqual((len(cases), problems), (3, []))


if __name__ == "__main__":
    unittest.main()
