import unittest
from datetime import date

from stock_options.flatfile_reprice import _details


class FlatFileRepriceTests(unittest.TestCase):
    def test_occ_ticker_is_parsed(self):
        self.assertEqual(_details("O:MRVL250131P00098000"), ("MRVL", date(2025, 1, 31), "put", 98.0))
        self.assertEqual(_details("O:AAPL250221C00200000"), ("AAPL", date(2025, 2, 21), "call", 200.0))


if __name__ == "__main__":
    unittest.main()
