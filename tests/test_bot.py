import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot


def make_bot(transport=None):
    tmp = tempfile.mkdtemp()
    state = bot.State(os.path.join(tmp, "state.json"))
    return bot.Bot(transport or bot.MockTransport(), "abcd1234", state)


class TestRounding(unittest.TestCase):
    def test_qty_round_down(self):
        self.assertEqual(bot.round_down_step(12345, 100), 12300)

    def test_price_round_tick(self):
        self.assertAlmostEqual(bot.round_price(123.456, 0.01), 123.46)


class TestSchedule(unittest.TestCase):
    def test_flatten_window(self):
        self.assertTrue(bot.in_flatten_window(datetime(2026, 12, 30, 20, 35, tzinfo=timezone.utc)))
        self.assertFalse(bot.in_flatten_window(datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)))

    def test_placement_window(self):
        self.assertFalse(bot.placement_open(datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)))
        self.assertFalse(bot.placement_open(datetime(2026, 12, 30, 13, 0, tzinfo=timezone.utc)))
        self.assertTrue(bot.placement_open(datetime(2026, 12, 30, 14, 35, tzinfo=timezone.utc)))
        self.assertFalse(bot.placement_open(datetime(2026, 12, 30, 21, 5, tzinfo=timezone.utc)))

    def test_ramp_tranches(self):
        self.assertEqual(bot.ramp(datetime(2026, 12, 30, 14, 35, tzinfo=timezone.utc)), 0.5)
        self.assertEqual(bot.ramp(datetime(2026, 12, 30, 15, 5, tzinfo=timezone.utc)), 1.0)


class TestTick(unittest.TestCase):
    def test_entry_orders_tagged_and_capped(self):
        b = make_bot()
        hb = b.tick(datetime(2026, 12, 30, 14, 35, tzinfo=timezone.utc))
        self.assertEqual(len(hb["orders"]), 8)
        for o in hb["orders"]:
            self.assertRegex(o["client_order_id"], r"^mf1\.abcd1234\.\d+$")
        notionals = [float(o["notional"]) for o in b.t.orders]
        self.assertTrue(all(n <= 0.24 * 100000 for n in notionals))
        # Tranche pertama separuh target: gross 24% equity, di bawah cap 48%.
        self.assertLessEqual(sum(notionals), 0.48 * 100000 + 1)
        self.assertTrue(all(o["asset_class"] == "stock" for o in b.t.orders))
        self.assertTrue(all(o["time_in_force"] == "day" and o["extended_hours"] is False
                            for o in b.t.orders))

    def test_counter_unique_across_ticks(self):
        b = make_bot()
        b.tick(datetime(2026, 12, 30, 14, 35, tzinfo=timezone.utc))
        b.tick(datetime(2026, 12, 30, 15, 5, tzinfo=timezone.utc))
        ids = [o["client_order_id"] for o in b.t.orders]
        self.assertEqual(len(ids), len(set(ids)))

    def test_volume_cap_blocks_buy(self):
        class CapTransport(bot.MockTransport):
            def request(self, method, path, body=None):
                if method == "POST":
                    return 422, {"code": "order_refused", "details": {"reason": "volume_cap"}}
                return super().request(method, path, body)
        b = make_bot(CapTransport())
        b.tick(datetime(2026, 12, 30, 14, 35, tzinfo=timezone.utc))
        self.assertTrue(b.state.data["blocked_buy"])

    def test_no_new_buy_before_flatten(self):
        b = make_bot()
        hb = b.tick(datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc))
        self.assertEqual(hb["orders"], [])


if __name__ == "__main__":
    unittest.main()
