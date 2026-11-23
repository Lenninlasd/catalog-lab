import unittest

from catalog_lab.prices import parse_cop


class ParseCopTest(unittest.TestCase):
    def test_clear_prices(self):
        cases = {
            "12.000": 12000, "$12.000": 12000, "$ 12,000 c/u": 12000, "12000": 12000, "1.200": 1200,
            "12 mil": 12000, "12mil": 12000, "12k": 12000, "12K": 12000, "12,5 mil": 12500, "12.5k": 12500,
            "45 mil pesos": 45000, "1.250.000": 1250000, "1'250.000": 1250000, "12.000,00": 12000,
            "$12,000.00": 12000, "12.000.": 12000,
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(parse_cop(text), expected)

    def test_bare_number_under_100_means_thousands(self):
        self.assertEqual(parse_cop("12"), 12000)
        self.assertEqual(parse_cop("a 5"), 5000)

    def test_multi_buy_reads_the_total(self):
        for text in ("2x20.000", "2 x $20.000", "2 por 20 mil", "2 en 20k"):
            with self.subTest(text):
                self.assertEqual(parse_cop(text), 20000)

    def test_doubtful_text_is_none(self):
        for text in ("", "precio por encargo", "500", "12.5", "10.000 - 15.000", "x6 28.000", "12.000 mil", "0"):
            with self.subTest(text):
                self.assertIsNone(parse_cop(text))


if __name__ == "__main__":
    unittest.main()
