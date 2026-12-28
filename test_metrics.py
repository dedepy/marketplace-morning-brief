"""Примеры на границах правил и проверка всей учебной выгрузки."""

import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

from metrics import Signal, ad_share_pct, analyze_product, select_alerts
from sales import Sale, load_sales

PREVIOUS = Sale(date(2026, 12, 25), "TEST", 10, 1000, 100, 110)
LAST = Sale(date(2026, 12, 26), "TEST", 10, 1000, 100, 100)


class MetricsTests(unittest.TestCase):
    def test_sample(self):
        history = load_sales(Path(__file__).parent / "data" / "sales.csv")
        found = select_alerts(history)
        self.assertEqual(
            [a.latest.sku for a in found],
            ["MUG-01", "VASE-03", "LAMP-02", "TOWEL-04"],
        )
        self.assertEqual([a.urgent for a in found], [True, True, False, False])
        mug, vase, lamp, towel = found
        self.assertAlmostEqual(mug.stock_days, 1.4)
        self.assertIsNone(vase.ad_share)
        self.assertEqual(vase.signals, (Signal.ADS_WITHOUT_REVENUE,))
        self.assertEqual((lamp.previous_avg, lamp.order_change, lamp.ad_share), (20, -40, 22))
        self.assertEqual(towel.signals, (Signal.HIGH_AD_SHARE,))

    def test_exactly_15_percent_and_7_days_are_allowed(self):
        result = analyze_product([PREVIOUS, replace(LAST, ads=150, stock=70)])
        self.assertFalse(result.signals)

    def test_just_across_both_limits(self):
        result = analyze_product([PREVIOUS, replace(LAST, ads=151, stock=69)])
        self.assertEqual(result.signals, (Signal.LOW_STOCK, Signal.HIGH_AD_SHARE))

    def test_two_days_are_low_but_not_urgent(self):
        result = analyze_product([PREVIOUS, replace(LAST, stock=20)])
        self.assertEqual(result.signals, (Signal.LOW_STOCK,))
        self.assertFalse(result.urgent)

    def test_exactly_30_percent_decline(self):
        result = analyze_product([PREVIOUS, replace(LAST, orders=7)])
        self.assertEqual(result.signals, (Signal.ORDER_DROP,))

    def test_small_baseline(self):
        result = analyze_product([replace(PREVIOUS, orders=4), replace(LAST, orders=2)])
        self.assertEqual(result.order_change, -50)
        self.assertFalse(result.signals)

    def test_no_sales_or_spend(self):
        days = [replace(day, orders=0, revenue=0, ads=0) for day in (PREVIOUS, LAST)]
        result = analyze_product(days)
        self.assertIsNone(result.stock_days)
        self.assertIsNone(result.order_change)
        self.assertIsNone(ad_share_pct(0, 0))
        self.assertFalse(result.signals)

    def test_empty_stock_does_not_imply_a_drop_in_demand(self):
        result = analyze_product([PREVIOUS, replace(LAST, orders=0, stock=0, revenue=0, ads=0)])
        self.assertEqual(result.signals, (Signal.NO_STOCK,))
        self.assertTrue(result.urgent)
