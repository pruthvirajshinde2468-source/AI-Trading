import unittest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from forex_copilot.dashboard.chart_panel import (
    _find_closest_time,
    _calculate_ema,
    _calculate_bollinger_bands,
    _calculate_rsi,
    _format_line_data
)
from forex_copilot.journal.trade_journal import TradeJournal

class TestChartPanel(unittest.TestCase):
    def test_find_closest_time(self):
        times = np.array([1700000000, 1700003600, 1700007200])
        # Exact match
        self.assertEqual(_find_closest_time(1700003600, times), 1700003600)
        # Close match
        self.assertEqual(_find_closest_time(1700003700, times), 1700003600)
        # Far match outside limit
        self.assertIsNone(_find_closest_time(1800000000, times))

    def test_calculate_ema(self):
        prices = np.array([10.0, 11.0, 12.0, 11.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
        ema = _calculate_ema(prices, 3)
        self.assertEqual(len(ema), 10)
        self.assertFalse(np.isnan(ema[-1]))

    def test_calculate_bollinger_bands(self):
        prices = np.array([10.0] * 30)
        upper, lower = _calculate_bollinger_bands(prices, 20, 2.0)
        self.assertEqual(len(upper), 30)
        self.assertEqual(len(lower), 30)
        # Constant prices means std_dev = 0, upper == lower == sma == 10.0
        self.assertAlmostEqual(upper[-1], 10.0)
        self.assertAlmostEqual(lower[-1], 10.0)

    def test_calculate_rsi(self):
        prices = np.array([50.0, 52.0, 51.0, 53.0, 54.0, 52.0, 51.0, 53.0, 55.0, 56.0, 54.0, 53.0, 55.0, 57.0, 58.0])
        rsi = _calculate_rsi(prices, 5)
        self.assertEqual(len(rsi), 15)
        # Value must be between 0 and 100
        self.assertTrue(0 <= rsi[-1] <= 100)

    def test_format_line_data(self):
        times = np.array([100, 200, 300])
        vals = [1.1, np.nan, 1.3]
        formatted = _format_line_data(times, vals)
        self.assertEqual(len(formatted), 2)
        self.assertEqual(formatted[0], {"time": 100, "value": 1.1})
        self.assertEqual(formatted[1], {"time": 300, "value": 1.3})
