"""
AMSS v5.0 - Trading Modules
All four trading modules with complete v5.0 specifications
"""

import logging
import time
import uuid
from typing import Optional, Dict
from datetime import datetime
import pytz

logger = logging.getLogger("AMSS.Modules")
IST = pytz.timezone("Asia/Kolkata")


class BaseModule:
    def __init__(self, name: str, config, api, risk, telegram):
        self.name = name
        self.cfg = config
        self.api = api
        self.risk = risk
        self.tg = telegram
        self.active_position = None
        self.daily_trades = 0
        self.last_trade_time = 0
        self.cooldown_until = 0
        self.consecutive_loss_weeks = 0
        self.disabled = False

    def _pos_id(self):
        return f"{self.name}_{uuid.uuid4().hex[:8]}"

    def _ist_ts(self):
        return datetime.now(IST).strftime("%H:%M:%S")

    def has_position(self):
        return self.active_position is not None

    def _calc_net_pnl(self, entry: float, exit_price: float, side: str, size: float, exit_is_maker: bool = False) -> float:
        """Calculate net P&L after fees (Delta India + 18% GST)"""
        raw_pnl = (exit_price - entry) * size if side == "buy" else (entry - exit_price) * size
        maker_fee_entry = entry * size * 0.0005 * 1.18      # 0.05% maker + GST
        if exit_is_maker:
            exit_fee = exit_price * size * 0.0005 * 1.18    # MM limit exit = maker
        else:
            exit_fee = exit_price * size * 0.001 * 1.18     # stop/market exit = taker
        return raw_pnl - maker_fee_entry - exit_fee

    def reset_daily(self):
        self.daily_trades = 0

    def is_in_cooldown(self) -> bool:
        return time.time() < self.cooldown_until

    def set_cooldown(self, seconds: float):
        self.cooldown_until = time.time() + seconds


# ─────────────────────────────────────────────────────────────────────────────
# MODULE 1: MARKET MAKING
# ─────────────────────────────────────────────────────────────────────────────
class MarketMakingModule(BaseModule):
    def __init__(self, config, api, risk, telegram):
        super().__init__("MM", config, api, risk, telegram)
        self.inventory_btc = 0.0
        self.active_bid_order = None
        self.active_ask_order = None
        self.active_bid_price = None
        self.active_ask_price = None
        self._prev_bid = None
        self._prev_ask = None
        self.last_cycle_time = 0
        self.fill_count = 0
        self.suspended = False  # Suspended (not cancelled) when directional active
        self.cycle_pnl = 0.0
        self.position_fills = {}  # bid_fill, ask_fill for tracking pairs
        self.last_fill_time = 0  # Cooldown tracking between fills
        self.peak_inventory_btc = 0.0  # Track max inventory hit today

    def reset_daily(self):
        super().reset_daily()
        self.peak_inventory_btc = 0.0  # Reset peak tracking each day

    def _calc_spread(self, vol_pct: float, funding_rate: float, is_uncertain: bool) -> float:
        spread = self.cfg.BASE_SPREAD_PCT
        if is_uncertain:
            spread *= self.cfg.UNCERTAIN_SPREAD_MULT
        if vol_pct and vol_pct > 0.05:
            spread = self.cfg.MAX_SPREAD_PCT
        if abs(funding_rate) > self.cfg.FUNDING_VOL_PCT:
            spread *= 1.25
        return max(self.cfg.MIN_SPREAD_PCT, min(spread, self.cfg.MAX_SPREAD_PCT))

    def _calc_skew(self, funding_rate: float, side_against: str) -> float:
        """Inventory skew + funding skew"""
        inv_skew = (self.inventory_btc / self.cfg.MAX_INVENTORY_BTC) * (spread := self.cfg.BASE_SPREAD_PCT / 2)
        funding_skew = 0.0
        if abs(funding_rate) > self.cfg.FUNDING_SKEW_THRESHOLD:
            # Long pays if positive, short pays if negative
            if (funding_rate > 0 and self.inventory_btc > 0) or (funding_rate < 0 and self.inventory_btc < 0):
                funding_skew = self.cfg.BASE_SPREAD_PCT * self.cfg.FUNDING_SKEW_EXTRA
        return inv_skew + funding_skew

    def suspend(self):
        """Suspend (not cancel) when directional position opens"""
        if not self.suspended:
            self.suspended = True
            logger.info("MM suspended due to directional position")

    def resume(self):
        """Resume when directional position closes"""
        if self.suspended:
            self.suspended = False
            logger.info("MM resumed")

    def run(self, regime: str, indicators: dict, obi: float, funding_rate: float,
            directional_active: bool) -> Optional[str]:
        """Main MM cycle. Returns action taken."""
        
        if regime not in ("SIDEWAYS", "UNCERTAIN"):
            logger.debug(f"MM skipped: regime={regime} (MM only runs in SIDEWAYS/UNCERTAIN)")
            # Close all open MM positions immediately on regime change
            price = indicators.get("price", 0)
            if price and self.position_fills:
                logger.info(f"MM regime exit: closing {len(self.position_fills)} positions @ ${price:,.2f}")
                for pos_id, fill in list(self.position_fills.items()):
                    pnl = self._calc_net_pnl(fill["price"], price, fill["side"], fill["size"])
                    self.risk.record_trade_pnl("MM", pnl)
                    self.risk.close_position(pos_id)
                    del self.position_fills[pos_id]
                    duration = (time.time() - fill["time"]) / 60
                    self.tg.trade_exit("MM", fill["side"], fill["size"], fill["price"],
                                       price, "REGIME_EXIT", pnl, self.cfg.DRY_RUN, duration)
                    logger.info(f"MM REGIME_EXIT: {fill['side']}@{fill['price']:.2f} → {price:.2f} PnL={pnl:.4f}")
                self.inventory_btc = 0.0
            self._check_timeouts(price)
            return "MM_REGIME_SKIP"
        if self.disabled or self.suspended:
            logger.info(f"MM skipped: disabled={self.disabled} suspended={self.suspended}")
            return None
        
        can, reason = self.risk.can_trade("MM")
        if not can:
            return None
        
        is_uncertain = regime == "UNCERTAIN"
        size = self.cfg.UNCERTAIN_MM_SIZE if is_uncertain else self.cfg.STANDARD_SIZE
        vol = indicators.get("vol_pct", 0)
        
        # Check inventory limit
        if abs(self.inventory_btc) >= self.cfg.MAX_INVENTORY_BTC:
            logger.debug("MM: Max inventory reached, skewing aggressively")
            return "INVENTORY_CAP"
        
        # Net delta check for MM sizing
        allowed, _ = self.risk.check_net_delta("MM", "buy", size)
        if not allowed:
            size = size * 0.5  # Reduce size if delta near limit
        
        # OBI gate
        if not self._obi_gate(obi, regime):
            return None
        
        # Price trend filter — don't buy into downtrend, don't sell into uptrend
        velocity = indicators.get("velocity", 0)
        if abs(velocity) > 0.001:  # 0.1% per candle = ~$70 move on $70k BTC
            if velocity < 0:
                logger.info(f"MM SKIP: price falling velocity={velocity:.4f} avoid buying into downtrend")
                return "MM_VELOCITY_SKIP"
            elif velocity > 0:
                logger.info(f"MM SKIP: price rising velocity={velocity:.4f} avoid selling into uptrend")
                return "MM_VELOCITY_SKIP"
        
        price = indicators["price"]
        spread = self._calc_spread(vol, funding_rate, is_uncertain)
        skew = self._calc_skew(funding_rate, "long" if self.inventory_btc > 0 else "short")
        
        bid = price * (1 - spread / 2 - skew)
        ask = price * (1 + spread / 2 + skew)
        
        # Place/update orders
        if self.active_bid_order:
            self.api.cancel_order(self.active_bid_order)
        if self.active_ask_order:
            self.api.cancel_order(self.active_ask_order)
        
        self.active_bid_price = float(bid)
        self.active_ask_price = float(ask)
        self.active_bid_order = self.api.place_limit_order(
            self.cfg.PRODUCT_ID, "buy", size, bid, post_only=True)
        self.active_ask_order = self.api.place_limit_order(
            self.cfg.PRODUCT_ID, "sell", size, ask, post_only=True)
        
        if self.active_bid_order:
            logger.info(f"MM quotes: Bid ${bid:,.2f} / Ask ${ask:,.2f} | Spread {spread*100:.3f}% | Inv {self.inventory_btc:.4f}")
        
        self.last_cycle_time = time.time()
        return "QUOTES_PLACED"

    def _obi_gate(self, obi: float, regime: str) -> bool:
        if regime == "UNCERTAIN":
            return True
        return self.cfg.OBI_GATE_LOW <= obi <= self.cfg.OBI_GATE_HIGH

    def on_fill(self, side: str, price: float, size: float, obi: float, indicators: dict):
        # Inventory cap gate — don't buy if already at max
        if side == "buy" and self.inventory_btc >= self.cfg.MAX_INVENTORY_BTC:
            logger.info(f"MM BLOCKED: inventory at cap {self.inventory_btc:.4f}/{self.cfg.MAX_INVENTORY_BTC}")
            return

        # Fix 1: Block naked shorts — only sell if we have long inventory
        if side == "sell" and self.inventory_btc <= 0:
            logger.info(f"MM BLOCKED naked short: inventory={self.inventory_btc:.4f}")
            return
        # Fix 2: Block naked longs on buy side if already short
        if side == "buy" and self.inventory_btc < 0:
            pass  # Allow — this closes a short position
        # Fix 3: 5min cooldown between fills to prevent churning
        now = time.time()
        if now - self.last_fill_time < 300:  # 5 minutes
            remaining = int((300 - (now - self.last_fill_time)) / 60)
            logger.info(f"MM fill cooldown active: {remaining}min remaining")
            return
        self.last_fill_time = now
        if side == "buy":
            self.inventory_btc += size
            if self.inventory_btc > self.peak_inventory_btc:
                self.peak_inventory_btc = self.inventory_btc
            self.active_bid_order = None
            spread = indicators.get("spread_pct", self.cfg.BASE_SPREAD_PCT)
            self.risk.record_mm_fill("buy")
            self.tg.mm_fill("buy", size, price, spread, self.inventory_btc,
                            self.cfg.MAX_INVENTORY_BTC, self.cfg.DRY_RUN)
            # Close oldest matching sell position if exists, otherwise open new
            closed = False
            for pos_id, fill in list(self.position_fills.items()):
                if fill["side"] == "sell":
                    pnl = self._calc_net_pnl(fill["price"], price, fill["side"], fill["size"], exit_is_maker=True)
                    self.risk.record_trade_pnl("MM", pnl)
                    self.risk.close_position(pos_id)
                    del self.position_fills[pos_id]
                    duration = (time.time() - fill["time"]) / 60
                    self.tg.trade_exit("MM", fill["side"], fill["size"], fill["price"],
                                       price, "SPREAD_CAPTURE", pnl, self.cfg.DRY_RUN, duration)
                    logger.info(f"MM position closed: SELL@{fill['price']:.2f} → BUY@{price:.2f} PnL={pnl:.4f}")
                    closed = True
                    break
            if not closed:
                pos_id = self._pos_id()
                self.risk.register_position(pos_id, "buy", size)
                self.position_fills[pos_id] = {"side": "buy", "price": price, "size": size, "time": time.time()}
        else:
            self.inventory_btc -= size
            self.active_ask_order = None
            self.risk.record_mm_fill("sell")
            self.tg.mm_fill("sell", size, price, self.cfg.BASE_SPREAD_PCT, self.inventory_btc,
                            self.cfg.MAX_INVENTORY_BTC, self.cfg.DRY_RUN)
            # Close oldest matching buy position
            for pos_id, fill in list(self.position_fills.items()):
                if fill["side"] == "buy":
                    pnl = self._calc_net_pnl(fill["price"], price, fill["side"], fill["size"], exit_is_maker=True)
                    self.risk.record_trade_pnl("MM", pnl)
                    self.risk.close_position(pos_id)
                    del self.position_fills[pos_id]
                    duration = (time.time() - fill["time"]) / 60
                    self.tg.trade_exit("MM", fill["side"], fill["size"], fill["price"],
                                       price, "SPREAD_CAPTURE", pnl, self.cfg.DRY_RUN, duration)
                    logger.info(f"MM position closed: BUY@{fill['price']:.2f} → SELL@{price:.2f} PnL={pnl:.4f}")
                    break
        
        # Check position timeout
        self._check_timeouts(indicators.get("price", price))

    def _check_timeouts(self, current_price: float):
        now = time.time()
        for pos_id, fill in list(self.position_fills.items()):
            if now - fill["time"] > self.cfg.MM_POSITION_TIMEOUT:
                logger.info(f"MM position timeout - force closing")
                side_close = "sell" if fill["side"] == "buy" else "buy"
                # Emergency close at market (skip in dry run)
                if not self.cfg.DRY_RUN:
                    self.api.place_market_order(self.cfg.PRODUCT_ID, side_close, fill["size"])
                pnl = self._calc_net_pnl(fill["price"], current_price, fill["side"], fill["size"])
                self.risk.record_trade_pnl("MM", pnl)
                self.risk.close_position(pos_id)
                del self.position_fills[pos_id]
                self.inventory_btc += fill["size"] if fill["side"] == "sell" else -fill["size"]
                self.tg.trade_exit("MM", fill["side"], fill["size"], fill["price"],
                                   current_price, "TIMEOUT_20MIN", pnl, self.cfg.DRY_RUN,
                                   (now - fill["time"]) / 60)
                self.last_fill_time = now  # Cooldown after timeout — prevent immediate re-entry


# ─────────────────────────────────────────────────────────────────────────────
# MODULE 2: TREND FOLLOWING
# ─────────────────────────────────────────────────────────────────────────────
class TrendModule(BaseModule):
    def __init__(self, config, api, risk, telegram, regime_engine):
        super().__init__("TREND", config, api, risk, telegram)
        self.regime_engine = regime_engine
        self.entry_price = None
        self.stop_loss = None
        self.take_profit = None
        self.side = None
        self.entry_time = None
        self.pos_id = None
        self.trail_activated = False
        self.trail_stop = None
        self.entry_order_id = None

    def can_enter(self, indicators: dict, obi: float, regime_duration_mins: float) -> tuple:
        """Check all 7 gates. Returns (can_enter, side, reason)"""
        
        # Basic checks
        can, reason = self.risk.can_trade("TREND")
        if not can:
            return False, None, reason
        if self.has_position():
            return False, None, "POSITION_OPEN"
        if self.is_in_cooldown():
            return False, None, "COOLDOWN"
        
        ind = indicators
        ema8, ema21, ema55 = ind.get("ema8"), ind.get("ema21"), ind.get("ema55")
        
        if not all([ema8, ema21, ema55]):
            return False, None, "INDICATORS_MISSING"
        
        # Gate 1: EMA Cross
        ema_long = ema8 > ema21
        ema_short = ema8 < ema21
        if not (ema_long or ema_short):
            return False, None, "NO_EMA_CROSS"
        
        side = "buy" if ema_long else "sell"

        # ADX minimum filter - no weak trends
        adx = ind.get("adx", 0)
        if adx < self.cfg.ADX_TREND_MIN:
            logger.info(f"TREND BLOCKED Gate1b: ADX_TOO_LOW adx={adx:.1f} need>{self.cfg.ADX_TREND_MIN}")
            return False, None, "ADX_TOO_LOW"

        logger.info(f"TREND Gate1 passed: side={side} ema8={ema8:.2f} ema21={ema21:.2f} adx={adx:.1f} price={ind.get('price',0):.2f}")
        
        # Gate 2+: OBI confirmation (2 or 3 checks)
        obi_ok, checks = self.regime_engine.obi_confirmed_directional(
            "long" if side == "buy" else "short")
        if not obi_ok:
            logger.info(f"TREND BLOCKED Gate2: OBI_NOT_CONFIRMED - need {checks} checks of {'>='+str(self.cfg.OBI_TREND_LONG) if side=='buy' else '<='+str(self.cfg.OBI_TREND_SHORT)}, got {[round(o,3) for _,o in self.regime_engine.obi_history[-3:]]}")
            logger.info(f"TREND BLOCKED Gate2: OBI={obi:.3f} threshold_short={self.cfg.OBI_TREND_SHORT} history={[round(o,3) for _,o in self.regime_engine.obi_history[-3:]]}")
            return False, None, f"OBI_NOT_CONFIRMED ({checks} checks)"
        
        # Gate 3: Volume
        vol_ratio = ind.get("vol_ratio", 0)
        if vol_ratio < self.cfg.VOL_RATIO_THRESHOLD:
            logger.info(f"TREND BLOCKED Gate3: VOL_TOO_LOW vol_ratio={vol_ratio:.2f} need>{self.cfg.VOL_RATIO_THRESHOLD}")
            return False, None, "VOL_TOO_LOW"
        
        # Gate 4: Velocity
        velocity = ind.get("velocity", 0)
        if velocity < self.cfg.VELOCITY_THRESHOLD:
            logger.info(f"TREND BLOCKED Gate4: VELOCITY_TOO_LOW velocity={velocity:.4f} need>{self.cfg.VELOCITY_THRESHOLD}")
            return False, None, "VELOCITY_TOO_LOW"
        
        # Gate 5: EMA-55 alignment (no counter-trend)
        price = ind["price"]
        if side == "buy" and price < ema55:
            return False, None, "BELOW_EMA55"
        if side == "sell" and price > ema55:
            return False, None, "ABOVE_EMA55"
        
        # Gate 6: Regime confirmed for 2 full cycles (10min)
        if regime_duration_mins < 15:
            logger.info(f"TREND BLOCKED Gate6: REGIME_NOT_CONFIRMED duration={regime_duration_mins:.1f}min need>15")
            return False, None, "REGIME_NOT_CONFIRMED"
        
        # Gate 7: Net delta
        size = self.cfg.STANDARD_SIZE
        if (ind.get("vol_ratio", 0) > 2.0 and
                obi > 0.70 and  # High confidence long
                datetime.now(IST).strftime("%H") in ["14", "15", "16", "17"]):  # US session
            size = self.cfg.HIGH_CONF_SIZE
        
        allowed, new_delta = self.risk.check_net_delta("TREND", side, size)
        if not allowed:
            return False, None, "NET_DELTA_LIMIT"
        
        logger.info(f"TREND ENTRY ATTEMPT: side={side} OBI={obi:.3f} vol_ratio={ind.get('vol_ratio',0):.2f} velocity={ind.get('velocity',0):.4f} regime_dur={regime_duration_mins:.1f}min")
        return True, side, "ALL_GATES_PASSED"

    def enter(self, indicators: dict, obi: float, checks: int) -> bool:
        price = indicators["price"]
        atr = indicators["atr"]
        side = "buy" if indicators.get("ema8", 0) > indicators.get("ema21", 0) else "sell"
        
        size = self.cfg.STANDARD_SIZE
        
        if atr is None:
            logger.warning("TREND: No ATR, cannot enter")
            return False
        
        stop = price - self.cfg.TREND_STOP_ATR_MULT * atr if side == "buy" else price + self.cfg.TREND_STOP_ATR_MULT * atr
        tp = price + self.cfg.TREND_TP_ATR_MULT * atr if side == "buy" else price - self.cfg.TREND_TP_ATR_MULT * atr
        
        order = self.api.place_limit_order(self.cfg.PRODUCT_ID, side, size, price, post_only=True)
        if not order:
            return False
        
        self.active_position = order
        self.entry_price = price
        self.stop_loss = stop
        self.take_profit = tp
        self.side = side
        self.entry_time = time.time()
        self.trail_activated = False
        self.trail_stop = None
        self.pos_id = self._pos_id()
        self.risk.register_position(self.pos_id, side, size)
        
        self.tg.trade_entry("TREND", side, size, price, stop, tp, {
            **indicators, "obi": obi, "obi_checks": checks,
            "net_delta": self.risk.get_net_delta()
        }, self.cfg.DRY_RUN)
        
        logger.info(f"TREND ENTRY: {side.upper()} {size} BTC @ ${price:,.2f} | SL ${stop:,.2f} | TP ${tp:,.2f}")
        # Persist position state for restart recovery
        import json
        state = {"side": self.side, "entry_price": self.entry_price,
                 "stop_loss": self.stop_loss, "take_profit": self.take_profit,
                 "size": size, "entry_time": self.entry_time, "pos_id": self.pos_id}
        open("logs/.trend_position.json", "w").write(json.dumps(state))
        return True

    def manage(self, indicators: dict, obi: float) -> Optional[str]:
        """Manage open trend position"""
        if not self.has_position():
            return None
        
        price = indicators["price"]
        atr = indicators.get("atr", 0)
        duration_mins = (time.time() - self.entry_time) / 60
        
        # Trail activation - only when price moves IN FAVOR
        if not self.trail_activated and atr:
            if self.side == "buy":
                profit = price - self.entry_price  # positive when price UP
            else:
                profit = self.entry_price - price  # positive when price DOWN
            if profit >= self.cfg.TREND_TRAIL_ACTIVATE * atr:
                self.trail_activated = True
                self.trail_stop = (price - self.cfg.TREND_TRAIL_DIST * atr if self.side == "buy"
                                   else price + self.cfg.TREND_TRAIL_DIST * atr)
                logger.info(f"TREND trail activated @ ${self.trail_stop:,.2f}")
        
        if self.trail_activated and atr:
            new_trail = (price - self.cfg.TREND_TRAIL_DIST * atr if self.side == "buy"
                         else price + self.cfg.TREND_TRAIL_DIST * atr)
            if self.side == "buy":
                self.trail_stop = max(self.trail_stop, new_trail)
            else:
                self.trail_stop = min(self.trail_stop, new_trail)
        
        exit_reason = None
        exit_price = price
        
        # Stop loss hit (path-accurate: check if ever touched)
        effective_stop = self.trail_stop if self.trail_activated else self.stop_loss
        logger.info(f"TREND CHECK: price={price:.2f} side={self.side} effective_stop={effective_stop:.2f} trail_active={self.trail_activated} sl={self.stop_loss:.2f}")
        if self.side == "buy" and price <= effective_stop:
            exit_reason = "TRAIL_STOP" if self.trail_activated else "STOP_LOSS"
            logger.info(f"{exit_reason} triggered: price={price:.2f} <= stop={effective_stop:.2f}")
        elif self.side == "sell" and price >= effective_stop:
            exit_reason = "TRAIL_STOP" if self.trail_activated else "STOP_LOSS"
            logger.info(f"{exit_reason} triggered: price={price:.2f} >= stop={effective_stop:.2f}")
        
        # Take profit
        if not exit_reason:
            if self.side == "buy" and price >= self.take_profit:
                exit_reason = "TAKE_PROFIT"
            elif self.side == "sell" and price <= self.take_profit:
                exit_reason = "TAKE_PROFIT"
        
        # EMA reversal exit - exit when EMA cross reverses
        if not exit_reason and duration_mins >= 5:
            ema8  = indicators.get("ema8", 0)
            ema21 = indicators.get("ema21", 0)
            if self.side == "buy" and ema8 < ema21:
                exit_reason = "EMA_REVERSAL"
            elif self.side == "sell" and ema8 > ema21:
                exit_reason = "EMA_REVERSAL"
        
        # Timeout
        # Timeout disabled
        # if not exit_reason and duration_mins > (self.cfg.TREND_TIMEOUT / 60):
        #     exit_reason = "TIMEOUT_90MIN"
        
        if exit_reason:
            return self._exit(price, exit_reason, duration_mins, self.cfg.STANDARD_SIZE)
        
        return None

    def _exit(self, exit_price: float, reason: str, duration_mins: float, size: float) -> str:
        order_type = "market" if reason in ["STOP_LOSS", "TIMEOUT_90MIN", "TIMEOUT"] else "limit"
        if not self.cfg.DRY_RUN:
            if order_type == "market":
                self.api.place_market_order(self.cfg.PRODUCT_ID,
                                            "sell" if self.side == "buy" else "buy", size)
            else:
                self.api.place_limit_order(self.cfg.PRODUCT_ID,
                                           "sell" if self.side == "buy" else "buy", size, exit_price)
        
        pnl = self._calc_net_pnl(self.entry_price, exit_price, self.side, size)
        self.risk.record_trade_pnl("TREND", pnl)
        self.risk.close_position(self.pos_id)
        
        self.tg.trade_exit("TREND", self.side, size, self.entry_price, exit_price,
                           reason, pnl, self.cfg.DRY_RUN, duration_mins)
        
        if pnl < 0:
            self.set_cooldown(self.cfg.RECOVERY_COOLDOWN)
        
        # Clear position state file
        import os
        try:
            os.remove("logs/.trend_position.json")
        except:
            pass
        # Clear position
        self.active_position = None
        self.entry_price = None
        self.side = None
        self.pos_id = None
        self.trail_activated = False
        
        return reason


# ─────────────────────────────────────────────────────────────────────────────
# MODULE 3: BREAKOUT
# ─────────────────────────────────────────────────────────────────────────────
class BreakoutModule(BaseModule):
    def __init__(self, config, api, risk, telegram):
        super().__init__("BREAKOUT", config, api, risk, telegram)
        self.entry_price = None
        self.stop_loss = None
        self.take_profit = None
        self.side = None
        self.entry_time = None
        self.pos_id = None
        self.trigger_price = None
        self.fill_attempt = 0
        self.initial_order_id = None
        self.chase_order_id = None
        self.initial_order_time = None

    def can_enter(self, indicators: dict, obi: float) -> tuple:
        can, reason = self.risk.can_trade("BREAKOUT")
        if not can:
            return False, None, reason
        if self.has_position():
            return False, None, "POSITION_OPEN"
        
        ind = indicators
        if not ind.get("bb_squeeze"):
            return False, None, "NO_BB_SQUEEZE"
        if not ind.get("bb_expansion"):
            return False, None, "NO_BB_EXPANSION"
        if ind.get("vol_ratio", 0) < self.cfg.VOL_BREAKOUT_RATIO:
            return False, None, "VOL_TOO_LOW"
        if ind.get("adx", 100) >= self.cfg.ADX_BREAKOUT_MAX:
            return False, None, "ADX_TOO_HIGH"
        
        # OBI spike (single check for breakout - speed priority)
        price = ind["price"]
        direction = "buy" if obi > 0.65 else ("sell" if obi < 0.35 else None)
        if not direction:
            return False, None, "NO_OBI_SPIKE"
        
        # Net delta
        allowed, _ = self.risk.check_net_delta("BREAKOUT", direction, self.cfg.BREAKOUT_MAX_SIZE)
        if not allowed:
            return False, None, "NET_DELTA_LIMIT"
        
        return True, direction, "BREAKOUT_DETECTED"

    def enter(self, indicators: dict, obi: float, side: str) -> bool:
        price = indicators["price"]
        bb_width = indicators.get("bb_width", 0.005)
        
        # Stop-limit 0.08% above trigger
        trigger = price
        limit_price = price * (1 + self.cfg.BREAKOUT_STOP_LIMIT_PCT if side == "buy"
                                else 1 - self.cfg.BREAKOUT_STOP_LIMIT_PCT)
        
        stop_loss = trigger - bb_width * price * self.cfg.BREAKOUT_STOP_LOSS_MULT if side == "buy" \
            else trigger + bb_width * price * self.cfg.BREAKOUT_STOP_LOSS_MULT
        take_profit = trigger + bb_width * price * self.cfg.BREAKOUT_TP_MULT if side == "buy" \
            else trigger - bb_width * price * self.cfg.BREAKOUT_TP_MULT
        
        order = self.api.place_stop_limit_order(
            self.cfg.PRODUCT_ID, side, self.cfg.BREAKOUT_MAX_SIZE, trigger, limit_price)
        
        if not order:
            return False
        
        self.initial_order_id = order.get("id")
        self.initial_order_time = time.time()
        self.trigger_price = trigger
        self.stop_loss = stop_loss
        self.take_profit = take_profit
        self.side = side
        self.fill_attempt = 1
        
        self.tg.trade_entry("BREAKOUT", side, self.cfg.BREAKOUT_MAX_SIZE, limit_price,
                            stop_loss, take_profit, {
                                **indicators, "obi": obi,
                                "entry_type": "STOP-LIMIT @ +0.08%",
                                "net_delta": self.risk.get_net_delta()
                            }, self.cfg.DRY_RUN)
        
        logger.info(f"BREAKOUT: {side.upper()} stop-limit @ ${limit_price:,.2f} | Trigger ${trigger:,.2f}")
        return True

    def check_fill_or_chase(self, indicators: dict) -> Optional[str]:
        """Check if initial order filled, or activate chase-limit"""
        if not self.initial_order_id and not self.chase_order_id:
            return None
        
        price = indicators["price"]
        now = time.time()
        
        # Check initial order
        if self.initial_order_id and self.fill_attempt == 1:
            elapsed = now - self.initial_order_time
            
            if elapsed >= self.cfg.BREAKOUT_INITIAL_WAIT:
                # Check if filled
                order = self.api.get_order(self.initial_order_id)
                if order and order.get("state") == "closed":
                    return self._on_fill(float(order.get("avg_fill_price", price)))
                
                # Not filled - check chase condition
                price_move = (price - self.trigger_price) / self.trigger_price
                if self.side == "sell":
                    price_move = -price_move
                
                if price_move > self.cfg.BREAKOUT_MIN_MOVE_FOR_CHASE:
                    # Activate chase
                    self.api.cancel_order(self.initial_order_id)
                    self.initial_order_id = None
                    chase_price = self.trigger_price * (1 + self.cfg.BREAKOUT_CHASE_LIMIT_PCT if self.side == "buy"
                                                        else 1 - self.cfg.BREAKOUT_CHASE_LIMIT_PCT)
                    self.tg.breakout_chase(self.trigger_price,
                                           self.trigger_price * (1 + self.cfg.BREAKOUT_STOP_LIMIT_PCT),
                                           chase_price, price_move)
                    
                    chase_order = self.api.place_limit_order(
                        self.cfg.PRODUCT_ID, self.side, self.cfg.BREAKOUT_MAX_SIZE, chase_price)
                    if chase_order:
                        self.chase_order_id = chase_order.get("id")
                        self.fill_attempt = 2
                        logger.info(f"BREAKOUT chase: ${chase_price:,.2f}")
                else:
                    # Price didn't move enough - cancel and skip
                    if elapsed >= self.cfg.BREAKOUT_TOTAL_WINDOW:
                        self.api.cancel_order(self.initial_order_id)
                        self.tg.breakout_skipped("TIMEOUT_NO_MOVE", self.trigger_price)
                        self._reset()
                        return "SKIPPED"
        
        # Check chase order
        if self.chase_order_id and self.fill_attempt == 2:
            order = self.api.get_order(self.chase_order_id)
            if order and order.get("state") == "closed":
                return self._on_fill(float(order.get("avg_fill_price", price)), is_chase=True)
            
            # Chase timeout
            chase_elapsed = now - self.initial_order_time
            if chase_elapsed >= self.cfg.BREAKOUT_TOTAL_WINDOW:
                self.api.cancel_order(self.chase_order_id)
                self.tg.breakout_skipped("TOTAL_WINDOW_EXPIRED", self.trigger_price)
                self._reset()
                return "SKIPPED"
        
        return None

    def _on_fill(self, fill_price: float, is_chase: bool = False) -> str:
        self.entry_price = fill_price
        self.entry_time = time.time()
        self.pos_id = self._pos_id()
        self.risk.register_position(self.pos_id, self.side, self.cfg.BREAKOUT_MAX_SIZE)
        self.active_position = True
        entry_type = "CHASE-LIMIT +0.12%" if is_chase else "STOP-LIMIT +0.08%"
        logger.info(f"BREAKOUT filled ({entry_type}): {self.side.upper()} @ ${fill_price:,.2f}")
        return "FILLED"

    def manage(self, indicators: dict) -> Optional[str]:
        if not self.active_position or not self.entry_price:
            return None
        
        price = indicators["price"]
        bb_upper = indicators.get("bb_upper")
        bb_lower = indicators.get("bb_lower")
        duration_mins = (time.time() - self.entry_time) / 60 if self.entry_time else 0
        
        exit_reason = None
        
        # Stop loss
        if self.side == "buy" and price <= self.stop_loss:
            exit_reason = "STOP_LOSS"
        elif self.side == "sell" and price >= self.stop_loss:
            exit_reason = "STOP_LOSS"
        
        # Take profit
        if not exit_reason:
            if self.side == "buy" and price >= self.take_profit:
                exit_reason = "TAKE_PROFIT"
            elif self.side == "sell" and price <= self.take_profit:
                exit_reason = "TAKE_PROFIT"
        
        # False breakout (price back inside BB within 1 candle)
        if not exit_reason and bb_upper and bb_lower:
            if self.side == "buy" and price < bb_upper:
                if duration_mins <= 5:
                    exit_reason = "FALSE_BREAKOUT"
            elif self.side == "sell" and price > bb_lower:
                if duration_mins <= 5:
                    exit_reason = "FALSE_BREAKOUT"
        
        # Timeout
        if not exit_reason and duration_mins > 30:
            exit_reason = "TIMEOUT_30MIN"
        
        if exit_reason:
            return self._exit(price, exit_reason, duration_mins)
        
        return None

    def _exit(self, exit_price: float, reason: str, duration_mins: float) -> str:
        self.api.place_market_order(self.cfg.PRODUCT_ID,
                                    "sell" if self.side == "buy" else "buy",
                                    self.cfg.BREAKOUT_MAX_SIZE)
        pnl = self._calc_net_pnl(self.entry_price, exit_price, self.side, self.cfg.BREAKOUT_MAX_SIZE)
        self.risk.record_trade_pnl("BREAKOUT", pnl)
        self.risk.close_position(self.pos_id)
        self.tg.trade_exit("BREAKOUT", self.side, self.cfg.BREAKOUT_MAX_SIZE,
                           self.entry_price, exit_price, reason, pnl, self.cfg.DRY_RUN, duration_mins)
        self._reset()
        return reason

    def _reset(self):
        self.active_position = None
        self.entry_price = None
        self.side = None
        self.pos_id = None
        self.trigger_price = None
        self.initial_order_id = None
        self.chase_order_id = None
        self.fill_attempt = 0


# ─────────────────────────────────────────────────────────────────────────────
# MODULE 4: RECOVERY / MEAN REVERSION
# ─────────────────────────────────────────────────────────────────────────────
class RecoveryModule(BaseModule):
    def __init__(self, config, api, risk, telegram):
        super().__init__("RECOVERY", config, api, risk, telegram)
        self.entry_price = None
        self.stop_loss = None
        self.take_profit = None
        self.side = None
        self.entry_time = None
        self.pos_id = None
        self.daily_trades_rec = 0

    def can_enter(self, indicators: dict, obi: float, vol_24h: float,
                  regime_engine) -> tuple:
        """Check all 9 conditions"""
        can, reason = self.risk.can_trade("RECOVERY")
        if not can:
            return False, None, reason
        if self.has_position():
            return False, None, "POSITION_OPEN"
        if self.daily_trades_rec >= self.cfg.RECOVERY_MAX_DAILY:
            return False, None, "DAILY_LIMIT"
        if self.is_in_cooldown():
            return False, None, "COOLDOWN"
        
        ind = indicators
        price = ind["price"]
        rsi = ind.get("rsi")
        vwap = ind.get("vwap")
        vwap_dist = ind.get("vwap_dist", 0)
        adx = ind.get("adx")
        adx_vel = ind.get("adx_vel", 0)
        ema55 = ind.get("ema55")
        
        # Cond 1: RSI extreme
        if rsi is None:
            return False, None, "NO_RSI"
        rsi_oversold = rsi < self.cfg.RSI_OVERSOLD
        rsi_overbought = rsi > self.cfg.RSI_OVERBOUGHT
        if not (rsi_oversold or rsi_overbought):
            return False, None, f"RSI_NOT_EXTREME ({rsi:.1f})"
        
        # Cond 2: VWAP distance
        if vwap_dist < self.cfg.VWAP_DIST_MIN:
            return False, None, f"VWAP_DIST_TOO_SMALL ({vwap_dist*100:.2f}%)"
        
        # Cond 3: Velocity slowing
        if not ind.get("vel_slowing"):
            return False, None, "VELOCITY_NOT_SLOWING"
        
        # Cond 4: Volume declining
        if not ind.get("vol_declining"):
            return False, None, "VOLUME_NOT_DECLINING"
        
        # Cond 5: ADX absolute and velocity
        if adx is None or adx >= self.cfg.ADX_RECOVERY_MAX:
            return False, None, f"ADX_TOO_HIGH ({adx})"
        if adx_vel and adx_vel >= self.cfg.ADX_VEL_RECOVERY_MAX:
            return False, None, f"ADX_ACCELERATING ({adx_vel:.1f}pts/hr)"
        
        # Cond 6: EMA-55 macro alignment
        side = "buy" if rsi_oversold else "sell"
        if ema55:
            if side == "buy" and price > ema55:
                return False, None, "ABOVE_EMA55_NOT_OVERSOLD"
            if side == "sell" and price < ema55:
                return False, None, "BELOW_EMA55_NOT_OVERBOUGHT"
        
        # Cond 7: OBI neutralising
        if not (self.cfg.UNCERTAIN_OBI_LOW <= obi <= self.cfg.UNCERTAIN_OBI_HIGH):
            return False, None, f"OBI_NOT_NEUTRAL ({obi:.3f})"
        
        # Cond 8: Macro vol guard
        if self.risk.check_macro_vol_guard(vol_24h):
            return False, None, "MACRO_VOL_GUARD"
        
        # Cond 9: Options expiry
        if regime_engine.is_options_expiry_window():
            return False, None, "OPTIONS_EXPIRY_WINDOW"
        
        # Net delta check
        allowed, _ = self.risk.check_net_delta("RECOVERY", side, self.cfg.RECOVERY_SIZE)
        if not allowed:
            return False, None, "NET_DELTA_LIMIT"
        
        return True, side, "ALL_9_CONDITIONS_MET"

    def enter(self, indicators: dict, obi: float, side: str, vol_24h: float) -> bool:
        price = indicators["price"]
        atr = indicators.get("atr", 0)
        vwap = indicators.get("vwap", price)
        
        stop = (price - self.cfg.RECOVERY_STOP_ATR_MULT * atr if side == "buy"
                else price + self.cfg.RECOVERY_STOP_ATR_MULT * atr) if atr else None
        
        # Hard $12 stop
        if stop:
            max_loss_per_btc = self.cfg.RECOVERY_HARD_STOP / self.cfg.RECOVERY_SIZE
            if side == "buy" and price - stop > max_loss_per_btc:
                stop = price - max_loss_per_btc
            elif side == "sell" and stop - price > max_loss_per_btc:
                stop = price + max_loss_per_btc
        
        # Target: 50% retracement to VWAP
        if vwap:
            tp = price + (vwap - price) * self.cfg.RECOVERY_TARGET_PCT
        else:
            tp = price * (1.005 if side == "buy" else 0.995)
        
        order = self.api.place_limit_order(self.cfg.PRODUCT_ID, side, self.cfg.RECOVERY_SIZE,
                                           price, post_only=True)
        if not order:
            return False
        
        self.active_position = order
        self.entry_price = price
        self.stop_loss = stop
        self.take_profit = tp
        self.side = side
        self.entry_time = time.time()
        self.pos_id = self._pos_id()
        self.daily_trades_rec += 1
        self.risk.register_position(self.pos_id, side, self.cfg.RECOVERY_SIZE)
        
        self.tg.trade_entry("RECOVERY", side, self.cfg.RECOVERY_SIZE, price, stop, tp, {
            **indicators, "obi": obi, "vol_24h": vol_24h,
            "net_delta": self.risk.get_net_delta()
        }, self.cfg.DRY_RUN)
        
        logger.info(f"RECOVERY ENTRY: {side.upper()} {self.cfg.RECOVERY_SIZE} BTC @ ${price:,.2f}")
        return True

    def manage(self, indicators: dict) -> Optional[str]:
        if not self.has_position():
            return None
        
        price = indicators["price"]
        duration_mins = (time.time() - self.entry_time) / 60 if self.entry_time else 0
        
        exit_reason = None
        
        # Hard $12 stop
        if self.stop_loss:
            if self.side == "buy" and price <= self.stop_loss:
                exit_reason = "STOP_LOSS"
            elif self.side == "sell" and price >= self.stop_loss:
                exit_reason = "STOP_LOSS"
        
        # Take profit
        if not exit_reason:
            if self.side == "buy" and price >= self.take_profit:
                exit_reason = "TAKE_PROFIT"
            elif self.side == "sell" and price <= self.take_profit:
                exit_reason = "TAKE_PROFIT"
        
        # Timeout
        if not exit_reason and duration_mins > 45:
            exit_reason = "TIMEOUT_45MIN"
        
        if exit_reason:
            return self._exit(price, exit_reason, duration_mins)
        
        return None

    def _exit(self, exit_price: float, reason: str, duration_mins: float) -> str:
        self.api.place_market_order(self.cfg.PRODUCT_ID,
                                    "sell" if self.side == "buy" else "buy",
                                    self.cfg.RECOVERY_SIZE)
        pnl = self._calc_net_pnl(self.entry_price, exit_price, self.side, self.cfg.RECOVERY_SIZE)
        self.risk.record_trade_pnl("RECOVERY", pnl)
        self.risk.close_position(self.pos_id)
        self.tg.trade_exit("RECOVERY", self.side, self.cfg.RECOVERY_SIZE,
                           self.entry_price, exit_price, reason, pnl, self.cfg.DRY_RUN, duration_mins)
        
        if pnl < 0:
            self.set_cooldown(self.cfg.RECOVERY_COOLDOWN)
        
        self.active_position = None
        self.entry_price = None
        self.side = None
        self.pos_id = None
        return reason

    def reset_daily(self):
        super().reset_daily()
        self.daily_trades_rec = 0
