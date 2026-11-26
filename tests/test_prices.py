import unittest

from catalog_lab.prices import implausible, parse_price


class ParsePriceTest(unittest.TestCase):
    def check(self, currency, cases):
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(parse_price(text, currency), expected)

    def test_clear_prices(self):
        self.check("COP", {
            "12.000": 12000, "$12.000": 12000, "$ 12,000 c/u": 12000, "12000": 12000, "1.200": 1200,
            "12 mil": 12000, "12mil": 12000, "12k": 12000, "12K": 12000, "12,5 mil": 12500, "12.5k": 12500,
            "45 mil pesos": 45000, "1.250.000": 1250000, "1'250.000": 1250000, "12.000,00": 12000,
            "$12,000.00": 12000, "12.000.": 12000,
        })

    def test_short_pesos_are_thousands(self):
        self.check("COP", {"12": 12000, "a 5": 5000, "$99": 99000, "$300": 300000, "12.5": 12500, "8,5": 8500})

    def test_euros_have_decimals_and_are_never_thousands(self):
        self.check("EUR", {
            "9.50": 9.5, "9,50 €": 9.5, "€2,5": 2.5, "12": 12, "99 €": 99, "0,10": 0.1, "+1,00 €": 1, "150": 150,
            "1.200,50 €": 1200.5, "1.200": 1200, "2 x 9,90 €": 9.9,
        })

    def test_free_is_zero_and_no_price_is_none(self):
        for currency in ("COP", "EUR"):
            self.check(currency, {"Gratis": 0, "toppings GRATIS": 0, "sin costo": 0, "0": 0, "": None, "precio por encargo": None})

    def test_multi_buy_reads_the_total(self):
        self.check("COP", dict.fromkeys(("2x20.000", "2 x $20.000", "2 por 20 mil", "2 en 20k"), 20000))

    def test_doubtful_text_is_none(self):
        self.check("COP", dict.fromkeys(("10.000 - 15.000", "x6 28.000", "12.000 mil", "1500.5"), None))
        self.check("EUR", dict.fromkeys(("9 - 12 €", "12k", "12 mil", "1.2.3"), None))

    def test_words_or_signs_that_could_change_the_amount_are_none(self):
        self.check("COP", dict.fromkeys((
            "desde 20.000", "Desde $20", "a partir de 20.000", "hasta 20.000", "12 mil quinientos", "1 millón",
            "1.5 millones", "-5.000", "20.000+", "aprox 20.000",
        ), None))
        self.check("EUR", dict.fromkeys(("desde 9,50", "-5"), None))

    def test_words_and_signs_that_do_not_change_the_amount_are_ignored(self):
        self.check("COP", {"20.000 pesos": 20000, "COP 12.000": 12000, "COP12.000": 12000, "8.000 por persona": 8000, "$5.000 cada uno": 5000, "+5.000": 5000})
        self.check("EUR", {"9,50 euros": 9.5, "EUR 9,50": 9.5})

    def test_an_offer_is_not_a_multi_buy_price(self):
        self.check("COP", {**dict.fromkeys(("2x1", "3x2", "2 por 1"), None), "2x20": 20000, "2x2k": 2000})

    def test_implausible(self):
        for price, currency, expected in [
            (0, "COP", False), (500, "COP", True), (1000, "COP", False), (9.5, "COP", True),
            (0, "EUR", False), (0.1, "EUR", False), (9.55, "EUR", False), (9.555, "EUR", True), (501, "EUR", True),
        ]:
            with self.subTest(price=price, currency=currency):
                self.assertEqual(implausible(price, currency), expected)


if __name__ == "__main__":
    unittest.main()
