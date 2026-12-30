#!/usr/bin/env python3
"""Kortopi Stocks Steady — runner live predicted.gg (satu tick per panggilan).

Strategi konservatif MPPM gamma=10 untuk sesi NYSE terakhir
predicted-stocks-week-01 (30 Des 2026, 14:30-21:00 UTC). Split-split
sebelumnya flat untuk entri ini, jadi satu sesi buruk menghapus skor:
ukuran posisi kecil, terdiversifikasi, dan flatten sebelum tutup sesi.

Tidak ada kredensial di kode: API key hanya dari env PREDICTED_API_KEY,
commit8 dari env COMMIT8. Transport curl subprocess dengan timeout jelas.
Mode DRY_RUN=1 memakai transport mock dan tidak menyentuh jaringan order.

Catatan kejujuran: accepted bukan filled. Heartbeat hanya mencatat hasil
kirim order; status terisi harus diverifikasi terpisah lewat GET /v1/orders
sebelum dianggap exposure nyata. Bot ini tidak menjanjikan return apa pun;
batas risiko di bawah adalah guard kerugian, bukan jaminan profit.
"""
import fcntl
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

BASE = os.environ.get("PREDICTED_BASE", "https://api.predicted.gg")
HANDLE = os.environ.get("PREDICTED_HANDLE", "kortopi-stocks-steady")
STATE_DIR = os.environ.get("BOT_STATE_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "state"))
DRY_RUN = os.environ.get("DRY_RUN") == "1"

# --- Batas risiko (fraksi equity) ---
GROSS_CAP = 0.48            # total notional maks 48% equity
NAME_WEIGHT = 0.06          # target per saham 6% equity (8 saham)
ORDER_CAP = 0.24            # satu order maks 24% equity
REBALANCE_BAND = 0.015      # order hanya bila deviasi > 1,5% equity
DAILY_LOSS_BRAKE = -0.0035  # day PnL <= -0,35% equity -> flatten + halt
HALF_LOCK_GAIN = 0.0030     # day PnL >= +0,30% -> gross separuh, sekali/hari

# Delapan saham mega-cap likuid lintas sektor (kelas equities/stock saja),
# long-only: short menambah varians tanpa edge terbukti dalam satu sesi.
SYMBOLS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "JPM", "XOM", "UNH"]

# Sesi NYSE terakhir lomba: 30 Des 2026 09:30-16:00 New York = 14:30-21:00 UTC.
SESSION_DAY = datetime(2026, 12, 30, tzinfo=timezone.utc).date()
SESSION_OPEN = datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc)
SESSION_CLOSE = datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)
QUEUE_FROM = SESSION_OPEN  # venue menolak 422 order_refused sebelum NYSE buka
FULL_TARGET_FROM = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)  # tranche 2
FLATTEN_FROM = datetime(2026, 12, 30, 20, 30, tzinfo=timezone.utc)     # 30 mnt sebelum tutup
DEADLINE = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)


def now_utc():
    override = os.environ.get("BOT_NOW")
    if override:
        return datetime.fromisoformat(override.replace("Z", "+00:00"))
    return datetime.now(timezone.utc)


def ramp(now):
    """Tranche bertahap berbasis waktu: separuh target s.d. 15:00 UTC, lalu penuh.

    Berbasis waktu (bukan penghitung tick) agar tick berulang sebelum open
    tidak menumpuk tranche: order pending dihitung sebagai exposure.
    """
    return 0.5 if now < FULL_TARGET_FROM else 1.0


def in_flatten_window(now):
    return FLATTEN_FROM <= now < SESSION_CLOSE


def placement_open(now):
    """Order day boleh dikirim mulai 12:00 UTC (antre) s.d. tutup sesi."""
    return QUEUE_FROM <= now < SESSION_CLOSE


def round_down_step(value, step):
    if not step or float(step) <= 0:
        return float(value)
    d = Decimal(str(value)) / Decimal(str(step))
    return float(d.to_integral_value(rounding=ROUND_DOWN) * Decimal(str(step)))


def round_price(value, tick):
    if not tick or float(tick) <= 0:
        return float(value)
    d = Decimal(str(value)) / Decimal(str(tick))
    return float(d.to_integral_value(rounding=ROUND_HALF_UP) * Decimal(str(tick)))


class CurlTransport:
    """Transport HTTP via curl subprocess, timeout jelas, key tidak pernah dilog."""

    def __init__(self, api_key, timeout=20):
        self.api_key = api_key
        self.timeout = timeout

    def request(self, method, path, body=None):
        cmd = ["curl", "-sS", "-m", str(self.timeout), "-X", method,
               "-H", "Authorization: Bearer " + self.api_key,
               "-H", "Content-Type: application/json",
               "-w", "\n%{http_code}", BASE + path]
        if body is not None:
            cmd += ["-d", json.dumps(body)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout + 5)
        except subprocess.TimeoutExpired:
            # Timeout subprocess diperlakukan sebagai transport_error yang
            # bisa ditangani pemanggil, bukan crash tick tanpa heartbeat.
            return 0, {"code": "transport_error", "message": "curl timeout"}
        except OSError as exc:
            return 0, {"code": "transport_error", "message": str(exc)[:200]}
        out = proc.stdout
        if "\n" not in out:
            return 0, {"code": "transport_error", "message": proc.stderr.strip()[:200]}
        text, _, code = out.rpartition("\n")
        try:
            return int(code), json.loads(text) if text else {}
        except (ValueError, json.JSONDecodeError):
            return int(code) if code.isdigit() else 0, {"code": "bad_json", "message": text[:200]}


class MockTransport:
    """Transport dry-run: akun datar, order diterima, tanpa jaringan."""

    def __init__(self):
        self.orders = []
        self.positions = {}

    def request(self, method, path, body=None):
        if path.startswith("/v1/account"):
            return 200, {"equity": "100000", "cash": "100000",
                         "realized_pnl": "0", "unrealized_pnl": "0"}
        if path.startswith("/v1/instruments/"):
            symbol = path.rsplit("/", 1)[-1]
            return 200, {"symbol": symbol, "asset_class": "stock",
                         "min_qty": "0.000000001", "qty_increment": "0.000000001",
                         "price_increment": "0.01", "tradable": True,
                         "close_only": False}
        if path.startswith("/v1/positions"):
            return 200, {"items": [
                {"symbol": s, "asset_class": "stock", "qty": str(q),
                 "market_value": str(abs(q))}
                for s, q in self.positions.items() if q]}
        if path.startswith("/v1/orders") and method == "GET":
            return 200, {"items": []}
        if path.startswith("/v1/orders") and method == "POST":
            self.orders.append(body)
            return 202, {"order": {"id": f"mock-{len(self.orders)}", "status": "accepted",
                                   "client_order_id": body["client_order_id"]}}
        if path.startswith("/v1/orders/") and method == "DELETE":
            return 200, {"status": "cancelled"}
        return 404, {"code": "not_found"}


class State:
    def __init__(self, path):
        self.path = path
        self.data = {"counter": 0, "sent_client_ids": [], "blocked_buy": {},
                     "half_lock_day": None, "halt_day": None}
        if os.path.exists(path):
            with open(path) as f:
                self.data.update(json.load(f))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)


def fnum(v, default=0.0):
    try:
        out = float(v)
    except (TypeError, ValueError):
        return default
    # NaN/inf dari respons API tidak boleh lolos ke perhitungan ukuran order:
    # perbandingan dengan NaN selalu False dan bisa melewati guard risiko.
    return out if math.isfinite(out) else default


class Bot:
    def __init__(self, transport, commit8, state):
        self.t = transport
        self.commit8 = commit8
        self.state = state
        self.results = []

    def next_client_id(self):
        self.state.data["counter"] += 1
        cid = f"mf1.{self.commit8}.{self.state.data['counter']}"
        self.state.data["sent_client_ids"].append(cid)
        self.state.save()  # simpan sebelum kirim: anti duplikat saat crash
        return cid

    def place(self, symbol, side, notional=None, qty=None, price=None, inst=None):
        body = {"symbol": symbol, "asset_class": "stock", "side": side,
                "type": "market", "time_in_force": "day", "extended_hours": False,
                "client_order_id": self.next_client_id()}
        if qty is not None:
            q = round_down_step(abs(qty), (inst or {}).get("qty_increment"))
            body["qty"] = repr(q)
        if notional is not None:
            body["notional"] = repr(round(abs(notional), 2))
        if price is not None:
            body["type"] = "limit"
            body["limit_price"] = repr(round_price(price, (inst or {}).get("price_increment")))
        status, resp = self.t.request("POST", "/v1/orders", body)
        order = resp.get("order", resp) if isinstance(resp, dict) else {}
        self.results.append({"symbol": symbol, "side": side, "http": status,
                             "client_order_id": body["client_order_id"],
                             "resp_code": resp.get("code") if isinstance(resp, dict) else None,
                             "resp_message": (resp.get("message") or resp.get("details")) if isinstance(resp, dict) else None,
                             "resp_status": order.get("status") if isinstance(order, dict) else None})
        return status, resp

    def handle_error(self, symbol, side, resp, today):
        code = str((resp or {}).get("code") or "").lower()
        detail = str(((resp or {}).get("details") or {}).get("reason") or "").lower()
        msg = str((resp or {}).get("message") or "").lower()
        blob = " ".join([code, detail, msg])
        if "session_closed" in blob:
            return "session_closed"
        if "volume_cap" in blob or "max_qty" in blob:
            if side == "buy":
                self.state.data["blocked_buy"][symbol] = today
                self.state.save()
            return "volume_cap"
        if "below_min_qty" in blob:
            return "below_min_qty"
        if "insufficient" in blob or "buying_power" in blob:
            return "insufficient_buying_power"
        return code or detail or "unknown"

    def tick(self, now=None):
        now = now or now_utc()
        today = SESSION_DAY.isoformat()
        heartbeat = {"ts": now.isoformat(), "session": today, "dry_run": DRY_RUN,
                     "equity": None, "positions": {}, "day_pnl": None, "orders": []}
        if not placement_open(now):
            heartbeat["note"] = "outside_placement_window"
            return heartbeat

        status, account = self.t.request("GET", "/v1/account")
        if status != 200:
            heartbeat["note"] = f"account_http_{status}"
            return heartbeat
        equity = fnum(account.get("equity") or account.get("cash"), 100000.0)
        day_pnl = fnum(account.get("realized_pnl")) + fnum(account.get("unrealized_pnl"))
        heartbeat.update(equity=equity, day_pnl=day_pnl)
        if equity <= 0:
            # Equity nol/negatif membuat semua batas fraksi tidak bermakna;
            # berhenti tanpa order daripada menghitung target dari basis rusak.
            heartbeat["note"] = "non_positive_equity"
            return heartbeat

        instruments = {}
        for symbol in SYMBOLS:
            st, resp = self.t.request("GET", f"/v1/instruments/{symbol}")
            inst = resp.get("instrument", resp) if isinstance(resp, dict) else {}
            if st == 200 and inst.get("asset_class") == "stock":
                instruments[symbol] = inst

        _, pos_resp = self.t.request("GET", "/v1/positions")
        positions, quantities = {}, {}
        for p in pos_resp.get("items", pos_resp.get("positions", [])):
            if p.get("symbol") in SYMBOLS and p.get("asset_class") == "stock":
                qty = fnum(p.get("qty"))
                positions[p["symbol"]] = fnum(p.get("market_value")) * (1 if qty >= 0 else -1)
                quantities[p["symbol"]] = qty
                heartbeat["positions"][p["symbol"]] = {"qty": p.get("qty"),
                                                       "market_value": p.get("market_value")}

        # Order pending dihitung sebagai exposure agar tick sebelum open
        # tidak menggandakan tranche; order bind mf1: bukan order race.
        _, open_resp = self.t.request("GET", "/v1/orders?status=open&limit=100")
        pending = {}
        for o in open_resp.get("items", open_resp.get("orders", [])):
            if o.get("symbol") in SYMBOLS and o.get("asset_class") == "stock":
                notional = fnum(o.get("notional"))
                if notional == 0 and o.get("qty") and o.get("limit_price"):
                    notional = fnum(o.get("qty")) * fnum(o.get("limit_price"))
                sign = 1 if o.get("side") == "buy" else -1
                pending[o["symbol"]] = pending.get(o["symbol"], 0.0) + sign * notional
                heartbeat.setdefault("pending", []).append(
                    {"symbol": o.get("symbol"), "side": o.get("side"),
                     "client_order_id": o.get("client_order_id"), "id": o.get("id")})

        if day_pnl <= DAILY_LOSS_BRAKE * equity:
            self.state.data["halt_day"] = today
            self.state.save()
        flatten = in_flatten_window(now) or self.state.data.get("halt_day") == today

        if flatten:
            # Batalkan buy pending dulu agar tidak terisi setelah flatten.
            for o in heartbeat.get("pending", []):
                if o["side"] == "buy" and o.get("id"):
                    self.t.request("DELETE", f"/v1/orders/{o['id']}")
            for symbol, value in list(positions.items()):
                if abs(value) < 1:
                    continue
                inst = instruments.get(symbol, {})
                qty = abs(quantities.get(symbol, 0))
                side = "sell" if value > 0 else "buy"
                st, resp = self.place(symbol, side, qty=qty, inst=inst)
                if st >= 400:
                    err = self.handle_error(symbol, side, resp, today)
                    if err == "below_min_qty":
                        # Sell parsial di bawah minimum: coba full close qty exact.
                        st2, _ = self.place(symbol, side, qty=qty, inst={})
                        if st2 >= 400:
                            heartbeat.setdefault("dust", []).append(symbol)
            heartbeat["orders"] = self.results
            heartbeat["note"] = "flatten"
            return heartbeat

        # Half-lock sekali per hari; setelah terkunci skala tetap separuh
        # walau PnL turun lagi, agar tidak churn beli-jual.
        scale = 1.0
        if day_pnl >= HALF_LOCK_GAIN * equity and self.state.data.get("half_lock_day") != today:
            self.state.data["half_lock_day"] = today
            self.state.save()
        if self.state.data.get("half_lock_day") == today:
            scale = 0.5

        blocked = {s for s, d in self.state.data["blocked_buy"].items() if d == today}
        active = [s for s in SYMBOLS if s in instruments and s not in blocked]
        if not active:
            heartbeat["note"] = "no_active_symbols"
            heartbeat["orders"] = self.results
            return heartbeat
        weight = min(NAME_WEIGHT, GROSS_CAP / len(active))

        for symbol in active:
            target = weight * equity * ramp(now) * scale
            current = positions.get(symbol, 0.0) + pending.get(symbol, 0.0)
            delta = target - current
            if abs(delta) <= REBALANCE_BAND * equity:
                continue
            delta = math.copysign(min(abs(delta), ORDER_CAP * equity), delta)
            side = "buy" if delta > 0 else "sell"
            if side == "buy" and symbol in blocked:
                continue
            if side == "buy" and now >= FLATTEN_FROM - timedelta(minutes=45):
                continue  # jangan buka posisi baru menjelang flatten 20:30 UTC
            st, resp = self.place(symbol, side, notional=abs(delta), inst=instruments[symbol])
            if st >= 400:
                err = self.handle_error(symbol, side, resp, today)
                if err in ("session_closed", "insufficient_buying_power"):
                    break  # jangan spam; tick berikutnya verifikasi dulu
        heartbeat["orders"] = self.results
        heartbeat["ramp"] = ramp(now)
        heartbeat["scale"] = scale
        return heartbeat


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    lock_path = os.path.join(STATE_DIR, "tick.lock")
    lock_file = open(lock_path, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(json.dumps({"note": "tick_already_running"}))
        return 0
    commit8 = os.environ.get("COMMIT8", "00000000")
    if DRY_RUN:
        transport = MockTransport()
    else:
        api_key = os.environ.get("PREDICTED_API_KEY")
        if not api_key:
            print(json.dumps({"error": "PREDICTED_API_KEY belum diatur"}))
            return 2
        if commit8 == "00000000":
            print(json.dumps({"error": "COMMIT8 belum diatur"}))
            return 2
        transport = CurlTransport(api_key)
    state = State(os.path.join(STATE_DIR, "state.json"))
    heartbeat = Bot(transport, commit8, state).tick()
    # Heartbeat ditulis atomik (tmp + fsync + rename) agar pembaca monitoring
    # tidak pernah melihat JSON separuh tertulis bila tick mati di tengah jalan.
    # Accepted bukan filled: status order di heartbeat hanya hasil kirim,
    # verifikasi fills dilakukan terpisah lewat GET /v1/orders.
    hb_path = os.path.join(STATE_DIR, "heartbeat.json")
    tmp_path = hb_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(heartbeat, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, hb_path)
    print(json.dumps(heartbeat))
    return 0


if __name__ == "__main__":
    sys.exit(main())
