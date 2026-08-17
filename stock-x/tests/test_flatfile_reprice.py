import unittest
from datetime import date

from stock_options.flatfile_reprice import MassiveFlatFileStore, MassiveStockFlatFileStore, _details


class FlatFileRepriceTests(unittest.TestCase):
    def test_occ_ticker_is_parsed(self):
        self.assertEqual(_details("O:MRVL250131P00098000"), ("MRVL", date(2025, 1, 31), "put", 98.0))
        self.assertEqual(_details("O:AAPL250221C00200000"), ("AAPL", date(2025, 2, 21), "call", 200.0))

    def test_stock_and_option_stores_use_distinct_dataset_prefixes(self):
        self.assertEqual(
            MassiveFlatFileStore.key(date(2025, 1, 8)),
            "us_options_opra/day_aggs_v1/2025/01/2025-01-08.csv.gz",
        )
        self.assertEqual(
            MassiveStockFlatFileStore.key(date(2025, 1, 8)),
            "us_stocks_sip/day_aggs_v1/2025/01/2025-01-08.csv.gz",
        )


if __name__ == "__main__":
    unittest.main()
