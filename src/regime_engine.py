"""
AMSS v5.0 - Regime Detection Engine
Detects market regime: SIDEWAYS, TRENDING, BREAKOUT, RECOVERY, UNCERTAIN, EMERGENCY
"""

import logging
import time
from typing import Optional, Tuple
from datetime import datetime, timezone
import pytz

logger = logging.getLogger("AMSS.Regime")
IST = pytz.timezone("Asia/Kolkata")


class RegimeEngine:
    def __init__(self, config, telegram, options_expiry_dates):
        self.cfg = config
        self.tg = telegram
        self.options_expiry_dates = options_expiry_dates
        
        self.current_regime = "UNCERTAIN"
        self.prev_regime = None
        self.regime_start = time.time()
        self.regime_cycle_count = 0
        
        # OBI state
        self.obi_history = []
        self.obi_check_times = []
        self.fast_market_mode = False
        self.fast_market_reset_time = None
        self.price_30s_window = []
        
        # Regime accuracy logging
        self.regime_log = []
        self.uncertain_start = None
        self.uncertain_alerted = False

    def _ist_now(self):
        return datetime.now(IST)

    def is_dead_hour(self) -> bool:
        now_ist = self._ist_now()
        hour = now_ist.hour
        return self.cfg.OBI_DEAD_HOURS_START <= hour < self.cfg.OBI_DEAD_HOURS_END

    def is_options_expiry_window(self) -> bool:
        now_ist = self._ist_now()
        for exp_date in self.options_expiry_dates:
            exp_ist = IST.localize(exp_date.replace(hour=13, minute=30))
            window_start = exp_ist.timestamp() - self.cfg.OPTIONS_EXPIRY_WINDOW_MINS * 60
            window_end = exp_ist.timestamp() + self.cfg.OPTIONS_EXPIRY_WINDOW_MINS * 60
            if window_start <= time.time() <= window_end:
                return True
        return False

    def update_obi(self, obi: float, current_price: float, timestamp: float = None):
        """Track OBI readings with 30s sub-window for fast market detection"""
        if timestamp is None:
            timestamp = time.time()
        
        self.obi_history.append((timestamp, obi))
        self.obi_check_times.append(timestamp)
        
        # Keep last 5 minutes of OBI
        cutoff = timestamp - 300
        self.obi_history = [(t, o) for t, o in self.obi_history if t > cutoff]
        
        # 30s price window for fast market detection
        self.price_30s_window.append((timestamp, current_price))
        self.price_30s_window = [(t, p) for t, p in self.price_30s_window if t > timestamp - 30]
        
        if len(self.price_30s_window) >= 2:
            oldest_price = self.price_30s_window[0][1]
            price_change = abs(current_price - oldest_price) / oldest_price
            if price_change > self.cfg.OBI_FAST_PRICE_PCT:
                if not self.fast_market_mode:
                    logger.info(f"Fast market mode activated: {price_change*100:.3f}% in 30s")
                self.fast_market_mode = True
                self.fast_market_reset_time = timestamp + self.cfg.OBI_FAST_RESET_MINS * 60
        
        if self.fast_market_mode and self.fast_market_reset_time and timestamp > self.fast_market_reset_time:
            self.fast_market_mode = False
            logger.info("Fast market mode deactivated")

    def obi_confirmed_directional(self, direction: str) -> Tuple[bool, int]:
        """Check if OBI confirms direction. Returns (confirmed, checks_used)"""
        if self.is_dead_hour() or self.is_options_expiry_window():
            return False, 0
        
        required_checks = 3 if self.fast_market_mode else 2
        threshold_long = self.cfg.OBI_TREND_LONG
        threshold_short = self.cfg.OBI_TREND_SHORT
        
        # Get last N OBI readings spaced ~60s apart
        now = time.time()
        recent = [(t, o) for t, o in self.obi_history if t > now - 180]
        
        if len(recent) < 1:
            return False, 0
        # Single latest OBI reading is sufficient
        latest_obi = recent[-1][1]
        if direction == "long":
            confirmed = latest_obi >= threshold_long
        else:
            confirmed = latest_obi <= threshold_short
        return confirmed, 1

    def obi_reversal_confirmed(self, direction: str) -> bool:
        """Stricter check for exit - needs 3 consecutive opposite readings over 3 min"""
        now = time.time()
        recent = [(t, o) for t, o in self.obi_history if t > now - 180]
        if len(recent) < 3:
            return False
        last3 = [o for _, o in recent[-3:]]
        threshold_long = self.cfg.OBI_TREND_LONG
        threshold_short = self.cfg.OBI_TREND_SHORT
        # Reversal: exit LONG when sellers take over (OBI drops low)
        # Reversal: exit SHORT when buyers take over (OBI rises high)
        if direction == "long":
            return all(o <= threshold_short for o in last3)
        else:
            return all(o >= threshold_long for o in last3)

    def obi_gate_mm(self, obi: float) -> bool:
        """OBI must be in 0.35-0.65 range for MM"""
        if self.is_dead_hour() or self.is_options_expiry_window():
            return True  # MM can run without OBI gate in these periods (with adjustments)
        return self.cfg.OBI_GATE_LOW <= obi <= self.cfg.OBI_GATE_HIGH

    def detect_regime(self, indicators: dict, obi: float, vol_24h: float) -> str:
        """Main regime detection - returns regime string"""
        price = indicators["price"]
        vol = indicators.get("vol_pct", 0)
        atr = indicators.get("atr", 0)
        ema8 = indicators.get("ema8", 0)
        ema21 = indicators.get("ema21", 0)
        ema_spread = indicators.get("ema_spread_pct", 0)
        adx = indicators.get("adx", 0)
        bb_squeeze = indicators.get("bb_squeeze", False)
        bb_expansion = indicators.get("bb_expansion", False)
        bb_width = indicators.get("bb_width", 0)
        
        # ─── EMERGENCY ──────────────────────────────────────────────
        if vol and vol > self.cfg.VOL_EMERGENCY:
            return "EMERGENCY"
        
        # ─── BREAKOUT: BB squeeze + expansion ───────────────────────
        if (bb_squeeze and bb_expansion and
                indicators.get("vol_ratio", 0) > self.cfg.VOL_BREAKOUT_RATIO and
                adx and adx < self.cfg.ADX_BREAKOUT_MAX):
            return "BREAKOUT"
        
        # ─── TRENDING: EMA cross + momentum + ADX minimum ───────────
        adx = indicators.get("adx", 0)
        trending_long = (ema8 and ema21 and ema8 > ema21 and
                         vol and vol > self.cfg.REGIME_VOL_TRENDING and
                         adx >= self.cfg.ADX_TREND_MIN and
                         indicators.get("velocity", 0) > self.cfg.VELOCITY_THRESHOLD)
        trending_short = (ema8 and ema21 and ema8 < ema21 and
                          vol and vol > self.cfg.REGIME_VOL_TRENDING and
                          adx >= self.cfg.ADX_TREND_MIN and
                          indicators.get("velocity", 0) > self.cfg.VELOCITY_THRESHOLD)
        if trending_long or trending_short:
            return "TRENDING"
        
        # ─── RECOVERY: RSI extreme + price far from VWAP ───────────
        rsi = indicators.get("rsi")
        vwap_dist = indicators.get("vwap_dist", 0)
        adx_vel = indicators.get("adx_vel", 0)
        if (rsi is not None and vwap_dist is not None):
            rsi_extreme = rsi < self.cfg.RSI_OVERSOLD or rsi > self.cfg.RSI_OVERBOUGHT
            vwap_far = vwap_dist > 0.015  # price >1.5% from VWAP
            adx_declining = adx_vel < 0  # ADX falling
            if rsi_extreme and vwap_far and adx_declining:
                return "RECOVERY"

        # ─── SIDEWAYS: flat EMA + low vol + stable OBI ──────────────
        if (vol and vol < self.cfg.REGIME_VOL_SIDEWAYS and
                atr and atr < self.cfg.ATR_SIDEWAYS_MAX and
                ema_spread < self.cfg.EMA_FLAT_PCT and
                not bb_squeeze and
                self.cfg.OBI_GATE_LOW <= obi <= self.cfg.OBI_GATE_HIGH):
            return "SIDEWAYS"
        
        # ─── UNCERTAIN: conflicting signals ─────────────────────────
        if (ema_spread < self.cfg.EMA_UNCERTAIN_PCT and
                self.cfg.UNCERTAIN_OBI_LOW <= obi <= self.cfg.UNCERTAIN_OBI_HIGH and
                self.cfg.VOL_UNCERTAIN_MIN <= vol <= self.cfg.VOL_UNCERTAIN_MAX and
                not bb_squeeze):
            return "UNCERTAIN"
        
        # Default to uncertain
        return "UNCERTAIN"

    def update(self, indicators: dict, obi: float, vol_24h: float) -> str:
        """Update regime state and handle transitions"""
        new_regime = self.detect_regime(indicators, obi, vol_24h)
        
        if new_regime != self.current_regime:
            # Require 2 consecutive cycles confirming the new regime before switching
            if new_regime == getattr(self, "_pending_regime", None):
                self._pending_count = getattr(self, "_pending_count", 0) + 1
            else:
                self._pending_regime = new_regime
                self._pending_count = 1

            # Fast switch to EMERGENCY or away from crash in 1 cycle
            fast_switch = (new_regime == "EMERGENCY" or 
                          (self.current_regime in ("SIDEWAYS", "UNCERTAIN") and 
                           new_regime == "TRENDING" and
                           indicators.get("vol_pct", 0) > 0.003))
            if self._pending_count >= (1 if fast_switch else 3):
                self.prev_regime = self.current_regime
                self.current_regime = new_regime
                self.regime_start = time.time()
                self.regime_cycle_count = 0
                self.uncertain_start = None
                self.uncertain_alerted = False
                self._pending_regime = None
                self._pending_count = 0

                if self.prev_regime:
                    logger.info(f"Regime: {self.prev_regime} → {new_regime}")
                    self.tg.regime_change(self.prev_regime, new_regime, {
                        **indicators, "obi": obi
                    })
        else:
            self._pending_regime = None
            self._pending_count = 0
            self.regime_cycle_count += 1
        
        # Uncertain duration alert
        if new_regime == "UNCERTAIN":
            if self.uncertain_start is None:
                self.uncertain_start = time.time()
            elapsed_hrs = (time.time() - self.uncertain_start) / 3600
            if elapsed_hrs > self.cfg.UNCERTAIN_ALERT_HOURS and not self.uncertain_alerted:
                self.tg.uncertain_duration_alert(elapsed_hrs)
                self.uncertain_alerted = True
        
        return new_regime

    def get_regime_duration_mins(self) -> float:
        return (time.time() - self.regime_start) / 60

    def log_regime_accuracy(self, regime: str, start_price: float, end_price: float,
                             path_stopped: bool, time_window_mins: int):
        """Log path-accurate regime accuracy"""
        entry = {
            "regime": regime,
            "start_price": start_price,
            "end_price": end_price,
            "price_change_pct": (end_price - start_price) / start_price,
            "path_stopped": path_stopped,
            "accurate": False,
            "timestamp": time.time()
        }
        
        # Path-accurate accuracy check
        pct_change = (end_price - start_price) / start_price
        
        if regime == "SIDEWAYS":
            entry["accurate"] = abs(pct_change) <= 0.004 and not path_stopped
        elif regime == "TRENDING":
            entry["accurate"] = abs(pct_change) > 0.003 and not path_stopped
        elif regime == "BREAKOUT":
            entry["accurate"] = abs(pct_change) > 0.005 and not path_stopped
        elif regime == "RECOVERY":
            entry["accurate"] = pct_change > 0.005 and not path_stopped  # Recovery = price recovered
        elif regime == "UNCERTAIN":
            entry["accurate"] = abs(pct_change) <= 0.004 and not path_stopped
        
        self.regime_log.append(entry)
        return entry["accurate"]

    def get_accuracy_stats(self) -> dict:
        if not self.regime_log:
            return {}
        total = len(self.regime_log)
        accurate = sum(1 for e in self.regime_log if e["accurate"])
        return {
            "total_cycles": total,
            "overall_accuracy": accurate / total if total > 0 else 0,
            "by_regime": {
                r: {
                    "total": len([e for e in self.regime_log if e["regime"] == r]),
                    "accurate": sum(1 for e in self.regime_log if e["regime"] == r and e["accurate"])
                }
                for r in ["SIDEWAYS", "TRENDING", "BREAKOUT", "RECOVERY", "UNCERTAIN"]
            }
        }
