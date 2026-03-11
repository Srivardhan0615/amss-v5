"""
AMSS v5.0 - Delta Exchange India API Connector
Handles all exchange communication for BTCUSD Perpetual
"""

import hashlib
import hmac
import time
import json
import logging
import requests
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger("AMSS.API")


class DeltaAPI:
    def __init__(self, api_key: str, api_secret: str, base_url: str, dry_run: bool = True):
        self.api_key = api_key
        self.api_secret = api_secret
        self.base_url = base_url
        self.dry_run = dry_run
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        self._simulated_balance = 1000.0  # For dry run
        self._simulated_orders = {}
        self._order_id_counter = 1000

    def _sign(self, method: str, path: str, timestamp: str, body: str = "") -> str:
        msg = method + timestamp + path + body
        return hmac.new(self.api_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()

    def _headers(self, method: str, path: str, body: str = "") -> dict:
        ts = str(int(time.time()))
        sig = self._sign(method, path, ts, body)
        return {
            "api-key": self.api_key,
            "signature": sig,
            "timestamp": ts,
            "Content-Type": "application/json"
        }

    def _request(self, method: str, endpoint: str, data: dict = None) -> Optional[dict]:
        url = self.base_url + endpoint
        body = json.dumps(data) if data else ""
        headers = self._headers(method, endpoint, body)
        try:
            resp = self.session.request(method, url, headers=headers, data=body, timeout=10)
            result = resp.json()
            if resp.status_code not in (200, 201):
                logger.error(f"API error {resp.status_code}: {result}")
                return None
            return result
        except Exception as e:
            logger.error(f"API request failed: {e}")
            return None

    # ─── MARKET DATA ────────────────────────────────────────────────
    def _unwrap(self, result) -> Optional[dict]:
        """Safely unwrap Delta India API response - handles both dict and list returns"""
        if result is None:
            return None
        if isinstance(result, list):
            return result[0] if result else None
        if isinstance(result, dict):
            if result.get("success") == False:
                return None
            inner = result.get("result", result)
            if isinstance(inner, list):
                return inner[0] if inner else None
            return inner
        return None

    def get_ticker(self, symbol: str) -> Optional[dict]:
        result = self._request("GET", f"/v2/tickers/{symbol}")
        return self._unwrap(result)

    def get_mark_price(self, symbol: str) -> Optional[float]:
        ticker = self.get_ticker(symbol)
        if ticker:
            mp = ticker.get("mark_price") or ticker.get("close") or ticker.get("last_price")
            return float(mp) if mp else None
        return None

    def get_orderbook(self, symbol: str, depth: int = 5) -> Optional[dict]:
        result = self._request("GET", f"/v2/l2orderbook/{symbol}?depth={depth}")
        return self._unwrap(result)

    def calculate_obi(self, symbol: str) -> Optional[float]:
        """Order Book Imbalance = buy_qty / (buy_qty + sell_qty)"""
        ob = self.get_orderbook(symbol, depth=10)
        if not ob:
            return None
        bids = ob.get("buy", [])
        asks = ob.get("sell", [])
        buy_qty = sum(float(b.get("size", 0)) for b in bids)
        sell_qty = sum(float(a.get("size", 0)) for a in asks)
        total = buy_qty + sell_qty
        if total == 0:
            return 0.5
        return buy_qty / total

    def get_candles(self, symbol: str, resolution: str = "5m", count: int = 200) -> Optional[List[dict]]:
        """Get OHLCV candles - handles Delta India's actual API response"""
        # Resolution map: Delta India uses minutes as integer strings
        res_map = {"1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m",
                   "30m": "30m", "1h": "1h", "2h": "2h", "4h": "4h",
                   "1d": "1d", "1w": "1w"}
        res = res_map.get(resolution, "5m")
        mins = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
                "1h": 60, "2h": 120, "4h": 240, "1d": 1440, "1w": 10080}
        candle_mins = mins.get(res, 5)

        end = int(time.time())
        start = end - (count * candle_mins * 60)

        result = self._request("GET",
            f"/v2/history/candles?symbol={symbol}&resolution={res}&start={start}&end={end}")

        if result is None:
            return None

        # Delta India returns: {"success": true, "result": [...candles...]}
        # BUT sometimes result is a list directly, or {"candles": [...]}
        raw = None
        if isinstance(result, dict):
            if result.get("success") == False:
                logger.error(f"Candles API error: {result}")
                return None
            inner = result.get("result", result)
            if isinstance(inner, list):
                raw = inner
            elif isinstance(inner, dict):
                # Try common nested keys
                raw = inner.get("candles") or inner.get("data") or inner.get("ohlcv") or []
            else:
                raw = []
        elif isinstance(result, list):
            raw = result
        else:
            logger.error(f"Unexpected candles response type: {type(result)}")
            return None

        if not raw:
            logger.warning("Empty candles list from API")
            return None

        # Normalize candle format - Delta India candles may use different key names
        # Format can be: {time, open, high, low, close, volume}
        # or array: [time, open, high, low, close, volume]
        normalized = []
        for c in raw:
            try:
                if isinstance(c, (list, tuple)):
                    # Array format: [timestamp, open, high, low, close, volume]
                    if len(c) >= 5:
                        normalized.append({
                            "time": c[0], "open": c[1], "high": c[2],
                            "low": c[3], "close": c[4],
                            "volume": c[5] if len(c) > 5 else 0
                        })
                elif isinstance(c, dict):
                    # Dict format - handle various key names
                    normalized.append({
                        "time": c.get("time") or c.get("timestamp") or c.get("t", 0),
                        "open":  float(c.get("open")  or c.get("o", 0)),
                        "high":  float(c.get("high")  or c.get("h", 0)),
                        "low":   float(c.get("low")   or c.get("l", 0)),
                        "close": float(c.get("close") or c.get("c", 0)),
                        "volume":float(c.get("volume") or c.get("v", 0)),
                    })
            except Exception as e:
                logger.debug(f"Skipping malformed candle: {c} | {e}")
                continue

        # Sort by time ascending
        normalized.sort(key=lambda x: x["time"])
        logger.debug(f"Fetched {len(normalized)} candles (resolution={res})")
        return normalized if normalized else None

    def get_funding_rate(self, symbol: str) -> Optional[float]:
        # Delta India: funding rate via dedicated endpoint
        try:
            result = self._request("GET", f"/v2/tickers/{symbol}")
            data = self._unwrap(result)
            if data:
                # Use only predicted_funding_rate - avoid funding_rate field (returns 1.0 artifact)
                rate = data.get("predicted_funding_rate") or data.get("next_funding_rate")
                if rate is not None:
                    rate = float(rate)
                    if abs(rate) < 0.1:  # Must be less than 10% to be valid
                        return rate
        except Exception:
            pass
        return 0.0

    def get_realized_vol_24h(self, symbol: str) -> Optional[float]:
        """Approximate 24h realized vol from candles"""
        candles = self.get_candles(symbol, resolution="1h", count=24)
        if not candles or len(candles) < 2:
            return None
        closes = [float(c["close"]) for c in candles]
        import math
        returns = [math.log(closes[i]/closes[i-1]) for i in range(1, len(closes))]
        if not returns:
            return None
        mean = sum(returns) / len(returns)
        variance = sum((r - mean) ** 2 for r in returns) / len(returns)
        vol = math.sqrt(variance * 24)  # Annualized-daily
        return vol

    # ─── ACCOUNT ────────────────────────────────────────────────────
    def get_balance(self) -> Optional[float]:
        if self.dry_run:
            return self._simulated_balance
        result = self._request("GET", "/v2/wallet/balances")
        if result and result.get("success"):
            balances = result.get("result", [])
            for b in balances:
                if b.get("asset_symbol") == "USD":
                    return float(b.get("available_balance", 0))
        return None

    def get_positions(self) -> List[dict]:
        if self.dry_run:
            return []
        result = self._request("GET", "/v2/positions/margined")
        if result and result.get("success"):
            return result.get("result", {}).get("positions", [])
        return []

    def get_net_delta(self) -> float:
        """Returns net delta in BTC across all open positions"""
        if self.dry_run:
            return 0.0
        positions = self.get_positions()
        net = 0.0
        for p in positions:
            size = float(p.get("size", 0))
            side = p.get("side", "")
            if side == "buy":
                net += size
            elif side == "sell":
                net -= size
        return net

    # ─── ORDER MANAGEMENT ───────────────────────────────────────────
    def place_limit_order(self, product_id: int, side: str, size: float,
                          limit_price: float, post_only: bool = True) -> Optional[dict]:
        if self.dry_run:
            return self._sim_order("limit", side, size, limit_price)
        data = {
            "product_id": product_id,
            "side": side,
            "order_type": "limit_order",
            "size": size,
            "limit_price": str(limit_price),
            "post_only": post_only
        }
        result = self._request("POST", "/v2/orders", data)
        if result and result.get("success"):
            return result.get("result", {})
        return None

    def place_stop_limit_order(self, product_id: int, side: str, size: float,
                               stop_price: float, limit_price: float) -> Optional[dict]:
        if self.dry_run:
            return self._sim_order("stop_limit", side, size, limit_price, stop_price)
        data = {
            "product_id": product_id,
            "side": side,
            "order_type": "stop_limit_order",
            "size": size,
            "stop_price": str(stop_price),
            "limit_price": str(limit_price)
        }
        result = self._request("POST", "/v2/orders", data)
        if result and result.get("success"):
            return result.get("result", {})
        return None

    def place_market_order(self, product_id: int, side: str, size: float) -> Optional[dict]:
        """EMERGENCY ONLY - Never for entries"""
        if self.dry_run:
            return self._sim_order("market", side, size, 0)
        data = {
            "product_id": product_id,
            "side": side,
            "order_type": "market_order",
            "size": size
        }
        result = self._request("POST", "/v2/orders", data)
        if result and result.get("success"):
            return result.get("result", {})
        return None

    def cancel_order(self, order_id: int) -> bool:
        if self.dry_run:
            self._simulated_orders.pop(str(order_id), None)
            return True
        result = self._request("DELETE", f"/v2/orders/{order_id}")
        return result is not None and result.get("success", False)

    def cancel_all_orders(self, product_id: int) -> bool:
        if self.dry_run:
            self._simulated_orders.clear()
            return True
        result = self._request("DELETE", f"/v2/orders", {"product_id": product_id})
        return result is not None and result.get("success", False)

    def get_order(self, order_id: int) -> Optional[dict]:
        if self.dry_run:
            return self._simulated_orders.get(str(order_id))
        result = self._request("GET", f"/v2/orders/{order_id}")
        if result and result.get("success"):
            return result.get("result", {})
        return None

    def _sim_order(self, order_type: str, side: str, size: float,
                   price: float, stop_price: float = None) -> dict:
        oid = str(self._order_id_counter)
        self._order_id_counter += 1
        order = {
            "id": oid,
            "order_type": order_type,
            "side": side,
            "size": size,
            "price": price,
            "stop_price": stop_price,
            "state": "open",
            "unfilled_size": size,
            "created_at": time.time()
        }
        self._simulated_orders[oid] = order
        return order

    def sim_fill_at_price(self, order_id: str, fill_price: float):
        """Simulate a fill for dry run"""
        if order_id in self._simulated_orders:
            self._simulated_orders[order_id]["state"] = "closed"
            self._simulated_orders[order_id]["avg_fill_price"] = fill_price
            self._simulated_orders[order_id]["unfilled_size"] = 0
