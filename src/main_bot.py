"""
AMSS v5.0 - Main Bot Orchestrator
Module sequencing, regime control, daily summary
"""

import logging
import time
import sys
import os
import signal
from datetime import datetime, timedelta
import pytz

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.config import *
from src.telegram_bot import TelegramNotifier
from src.exchange_api import DeltaAPI
from src.indicators import IndicatorEngine
from src.regime_engine import RegimeEngine
from src.risk_manager import RiskManager
from src.modules import MarketMakingModule, TrendModule, BreakoutModule, RecoveryModule

def _setup_logging():
    """Setup logging only once - prevents duplicate lines"""
    root = logging.getLogger()
    if hasattr(root, '_amss_configured'):
        return
    root._amss_configured = True
    root.handlers.clear()
    os.makedirs("logs", exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    fh = logging.FileHandler("logs/amss_v5.log")
    fh.setFormatter(fmt)
    root.setLevel(logging.INFO)
    root.addHandler(fh)

_setup_logging()
logger = logging.getLogger("AMSS.Main")
IST = pytz.timezone("Asia/Kolkata")


class AMSSBot:
    def __init__(self):
        logger.info("Initializing AMSS v5.0...")
        
        # Core components
        self.tg = TelegramNotifier(TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)
        self.api = DeltaAPI(DELTA_API_KEY, DELTA_API_SECRET, DELTA_BASE_URL, DRY_RUN)
        self.indicators = IndicatorEngine()
        self.risk = RiskManager(self, self.tg)  # Pass config via self
        self.risk._mm_ref = None  # Will be set after MM init
        
        # Pass config attributes
        import config.config as cfg
        self.cfg = cfg
        self.risk.cfg = cfg
        
        # Regime engine
        self.regime_engine = RegimeEngine(cfg, self.tg, OPTIONS_EXPIRY_DATES_2026)
        
        # Trading modules
        self.mm = MarketMakingModule(cfg, self.api, self.risk, self.tg)
        self.risk._mm_ref = self.mm  # Link MM to risk for toxic flow cooldown
        self.trend = TrendModule(cfg, self.api, self.risk, self.tg, self.regime_engine)
        self.breakout = BreakoutModule(cfg, self.api, self.risk, self.tg)
        self.recovery = RecoveryModule(cfg, self.api, self.risk, self.tg)
        
        # State
        self.running = False
        self.current_regime = "UNCERTAIN"
        self.vol_24h = 0.0
        self.last_candle_time = 0
        self.last_obi_time = 0
        self.last_daily_summary = datetime.now(IST).date()
        self.last_funding_check = 0
        
        # Stats for daily summary
        self.stats = {
            "mm_pnl": 0, "trend_pnl": 0, "bo_pnl": 0, "rec_pnl": 0,
            "mm_trades": 0, "trend_trades": 0, "bo_trades": 0, "rec_trades": 0,
            "regime_counts": {"SIDEWAYS": 0, "TRENDING": 0, "BREAKOUT": 0, "RECOVERY": 0, "UNCERTAIN": 0},
            "total_cycles": 0, "win_count": 0, "total_trades": 0
        }
        
        signal.signal(signal.SIGINT, self._shutdown)
        signal.signal(signal.SIGTERM, self._shutdown)

    def _shutdown(self, sig, frame):
        logger.info("Shutdown signal received")
        self.running = False

    def _ist_now(self):
        return datetime.now(IST)

    def get_candles_and_indicators(self):
        """Fetch candles and compute all indicators"""
        candles = self.api.get_candles(SYMBOL, f"{CANDLE_MINUTES}m", CANDLE_LOOKBACK)
        if not candles or len(candles) < 60:
            logger.warning("Insufficient candles")
            return None
        return self.indicators.update(candles)

    def get_obi(self):
        """Get current OBI"""
        return self.api.calculate_obi(SYMBOL)

    def check_funding_alerts(self, funding_rate: float, indicators: dict):
        """Check funding rate and alert if needed"""
        now = time.time()
        if now - self.last_funding_check < 240:  # Every 4 minutes
            return
        self.last_funding_check = now
        
        if abs(funding_rate) > FUNDING_EXTREME_PCT:
            side = "long" if funding_rate > 0 else "short"
            self.tg.funding_alert(funding_rate, side, "HALT_MM")
            logger.warning(f"Extreme funding: {funding_rate*100:.4f}%")
        
        # Pre-settlement check - square at T-70 or T-90 on macro events
        now_ist = self._ist_now()
        for ft_h, ft_m in FUNDING_TIMES_IST:
            settlement = now_ist.replace(hour=ft_h, minute=ft_m, second=0)
            mins_to_settlement = (settlement.timestamp() - now_ist.timestamp()) / 60
            square_mins = FUNDING_SQUARE_MACRO_MINS  # Conservative
            
            if 0 < mins_to_settlement <= square_mins:
                if self.mm.inventory_btc != 0 and abs(funding_rate) > 0.00005:
                    logger.info(f"Pre-settlement square: T-{mins_to_settlement:.0f}min")
                    self.tg.funding_alert(funding_rate, "inventory",
                                         f"SQUARING inventory before {ft_h}:{ft_m:02d} IST settlement")

    def _is_trend_session(self) -> bool:
        """Only trade trends during active sessions"""
        hour = datetime.now(IST).hour
        # MM only during dead hours (00:00-08:00 IST)
        if self.cfg.SESSION_MM_ONLY_START <= hour < self.cfg.SESSION_MM_ONLY_END:
            return False
        return True

    def run_module_sequencing(self, regime: str, indicators: dict, obi: float):
        """
        Priority-based module sequencing (v5.0 core architecture):
        1. EMERGENCY: overrides all
        2. Net-delta limit: checked before every trade
        3. Active trend: MM suspended
        4. Active breakout: blocks new trend entries
        5. Recovery: only when all above idle
        6. Market Making: fills remaining time
        """
        
        # Priority 1: Emergency
        if regime == "EMERGENCY":
            if not self.risk.emergency_halted:
                self.risk.activate_emergency(f"EMERGENCY regime detected", self.vol_24h)
                self.api.cancel_all_orders(PRODUCT_ID)
            return
        
        # Module management for active positions
        if self.trend.has_position():
            result = self.trend.manage(indicators, obi)
            if result:
                logger.info(f"Trend exit: {result}")
                self.mm.resume()
        
        if self.breakout.has_position():
            result = self.breakout.manage(indicators)
            if result:
                logger.info(f"Breakout exit: {result}")
                self.mm.resume()
        
        if self.recovery.has_position():
            result = self.recovery.manage(indicators)
            if result:
                logger.info(f"Recovery exit: {result}")
        
        # Check pending breakout fill/chase
        if self.breakout.initial_order_id or self.breakout.chase_order_id:
            self.breakout.check_fill_or_chase(indicators)
        
        # Priority 3+: Check if directional active → suspend MM
        any_directional = (self.trend.has_position() or
                           self.breakout.has_position() or
                           self.breakout.initial_order_id is not None)
        
        if any_directional:
            self.mm.suspend()
        
        # New entries by regime
        if regime == "BREAKOUT" and not self.breakout.has_position() and not self.breakout.initial_order_id:
            can_enter, side, reason = self.breakout.can_enter(indicators, obi)
            if can_enter and side:
                if self.breakout.enter(indicators, obi, side):
                    self.mm.suspend()
                    logger.info(f"BREAKOUT entry: {side}")
        
        if regime == "TRENDING" and not any_directional:
            if not self._is_trend_session():
                logger.info("Trend skipped - MM only session (00:00-08:00 IST)")
            else:
                can_enter, side, reason = self.trend.can_enter(
                    indicators, obi, self.regime_engine.get_regime_duration_mins())
                if can_enter and side:
                    if self.trend.enter(indicators, obi, 2 if not self.regime_engine.fast_market_mode else 3):
                        self.mm.suspend()
                    logger.info(f"TREND entry: {side}")
                else:
                    logger.debug(f"Trend blocked: {reason}")
        
        # Priority 5: Recovery (only when all above idle)
        if (regime == "RECOVERY" and
                not any_directional and not self.recovery.has_position()):
            can_enter, side, reason = self.recovery.can_enter(
                indicators, obi, self.vol_24h, self.regime_engine)
            if can_enter and side:
                self.recovery.enter(indicators, obi, side, self.vol_24h)
            else:
                if reason not in ["DAILY_LIMIT", "POSITION_OPEN", "COOLDOWN"]:
                    logger.debug(f"Recovery blocked: {reason}")
        
        # Priority 6: Market Making (when no directional active or inventory < 50%)
        if regime in ["SIDEWAYS", "UNCERTAIN"] and not any_directional:
            self.mm.resume()
            funding_rate = self.api.get_funding_rate(SYMBOL) or 0
            self.mm.run(regime, indicators, obi, funding_rate,
                        any_directional)
            # Dry-run fill simulation: if price crosses bid/ask, trigger on_fill
            # Dry-run fill simulation using previous cycle prices
            if self.cfg.DRY_RUN:
                try:
                    price = indicators["price"]
                    size = self.cfg.UNCERTAIN_MM_SIZE if regime == "UNCERTAIN" else self.cfg.STANDARD_SIZE
                    prev_bid = getattr(self.mm, "_prev_bid", None)
                    prev_ask = getattr(self.mm, "_prev_ask", None)
                    # Always clear prev prices to prevent runaway fills
                    self.mm._prev_bid = None
                    self.mm._prev_ask = None
                    # Staleness guard: clear cached prices every cycle
                    # so bid is always recalculated from current price
                    self.mm._bid_age = getattr(self.mm, "_bid_age", 0) + 1
                    if self.mm._bid_age > 1:
                        self.mm._prev_bid = None
                        self.mm._prev_ask = None
                        self.mm._bid_age = 0
                    can_fill, reason = self.risk.can_trade("MM")
                    if prev_bid and prev_ask and isinstance(prev_bid, float) and isinstance(prev_ask, float) and can_fill and not self.mm.suspended:
                        if price <= prev_bid:
                            logger.info(f"MM DRY FILL: BID filled at ${prev_bid:,.2f}")
                            self.mm.on_fill("buy", prev_bid, size, obi, indicators)
                        elif price >= prev_ask:
                            logger.info(f"MM DRY FILL: ASK filled at ${prev_ask:,.2f}")
                            self.mm.on_fill("sell", prev_ask, size, obi, indicators)
                    # Store current cycle prices for next cycle
                    bid_price = getattr(self.mm, "active_bid_price", None)
                    ask_price = getattr(self.mm, "active_ask_price", None)
                    if bid_price and isinstance(bid_price, float):
                        self.mm._prev_bid = bid_price
                        self.mm._prev_ask = ask_price
                except Exception as e:
                    logger.debug(f"MM fill sim error: {e}")

    def send_daily_summary(self):
        """Send daily summary at end of day"""
        summary = self.risk.get_summary()
        total_cycles = self.stats["total_cycles"]
        regime_counts = self.stats["regime_counts"]
        
        regime_pcts = {}
        for k, v in regime_counts.items():
            regime_pcts[k.lower() + "_pct"] = (v / total_cycles * 100) if total_cycles > 0 else 0
        
        self.tg.daily_summary({
            "daily_pnl": summary["daily_pnl"],
            "weekly_pnl": summary["weekly_pnl"],
            "mm_pnl": getattr(self.risk, "mm_pnl", 0),
            "trend_pnl": getattr(self.risk, "trend_pnl", 0),
            "bo_pnl": getattr(self.risk, "bo_pnl", 0),
            "rec_pnl": getattr(self.risk, "rec_pnl", 0),
            "mm_trades": getattr(self.risk, "mm_trades", 0),
            "trend_trades": getattr(self.risk, "trend_trades", 0),
            "bo_trades": getattr(self.risk, "bo_trades", 0),
            "rec_trades": getattr(self.risk, "rec_trades", 0),
            **regime_pcts,
            "win_rate": summary["win_rate"],
            "regime_accuracy": self.regime_engine.get_accuracy_stats().get("overall_accuracy", 0),
            "max_inventory": self.mm.peak_inventory_btc,
            "delta_blocks": 0,
            "weekly_pnl": summary["weekly_pnl"]
        })

    def main_loop(self):
        """Main trading loop - runs every 60 seconds (1 OBI cycle)"""
        logger.info("Starting main loop...")
        # Restore position state if bot restarted mid-trade
        import json, os
        pos_file = "logs/.trend_position.json"
        if os.path.exists(pos_file):
            try:
                state = json.loads(open(pos_file).read())
                self.trend.side = state["side"]
                self.trend.entry_price = state["entry_price"]
                self.trend.stop_loss = state["stop_loss"]
                self.trend.take_profit = state["take_profit"]
                self.trend.entry_time = state["entry_time"]
                self.trend.pos_id = state["pos_id"]
                self.trend.trail_activated = False
                self.trend.trail_stop = None
                # Critical: set active_position so has_position() returns True
                self.trend.active_position = {"id": state["pos_id"], "restored": True}
                self.mm.suspend()
                logger.info(f"✅ Restored open position: {state['side']} @ ${state['entry_price']:,.2f}")
            except Exception as e:
                logger.warning(f"Could not restore position: {e}")
        
        while self.running:
            try:
                loop_start = time.time()
                now_ist = self._ist_now()
                
                # Reset daily stats at 06:00 IST
                summary_flag = f"logs/.summary_{now_ist.date()}"
                import os
                if now_ist.hour >= 6 and not os.path.exists(summary_flag):
                    self.send_daily_summary()
                    open(summary_flag, "w").write("sent")
                    self.last_daily_summary = now_ist.date()
                    self.mm.reset_daily()
                    self.trend.reset_daily()
                    self.breakout.reset_daily()
                    self.recovery.reset_daily()
                
                # Reset weekly on Monday 06:00
                if now_ist.weekday() == 0 and now_ist.hour == 6 and now_ist.minute < 1:
                    self.risk.reset_weekly()
                
                # Check risk halts
                can, reason = self.risk.can_trade()
                if not can:
                    logger.info(f"Trading halted: {reason}")
                    time.sleep(60)
                    continue
                
                # Get market data
                ind = self.get_candles_and_indicators()
                if not ind:
                    time.sleep(10)
                    continue
                
                # Get OBI
                obi = self.get_obi()
                if obi is None:
                    obi = 0.5
                
                # Update OBI tracking
                self.regime_engine.update_obi(obi, ind["price"])
                
                # Get 24h realized vol
                self.vol_24h = self.api.get_realized_vol_24h(SYMBOL) or self.vol_24h
                
                # Emergency vol check
                if self.risk.check_emergency(self.vol_24h):
                    time.sleep(60)
                    continue
                
                # Options expiry alert
                if self.regime_engine.is_options_expiry_window():
                    logger.info("Options expiry window active - reduced activity")
                
                # Update regime
                self.current_regime = self.regime_engine.update(ind, obi, self.vol_24h)
                self.stats["regime_counts"][self.current_regime] = \
                    self.stats["regime_counts"].get(self.current_regime, 0) + 1
                self.stats["total_cycles"] += 1
                
                # Funding check
                funding_rate = self.api.get_funding_rate(SYMBOL) or 0
                self.check_funding_alerts(funding_rate, ind)
                
                # Run module sequencing
                if PHASE >= 2 or (PHASE == 1 and False):  # Phase 1 = log only
                    self.run_module_sequencing(self.current_regime, ind, obi)
                else:
                    # Phase 1: Log only mode - no trading
                    logger.info(
                        f"[PHASE {PHASE} LOG] Regime={self.current_regime} | "
                        f"Price=${ind['price']:,.2f} | OBI={obi:.3f} | "
                        f"ATR=${ind.get('atr',0):.2f} | "
                        f"ADX={ind.get('adx',0):.1f} | "
                        f"RSI={ind.get('rsi',0):.1f} | "
                        f"Vol={ind.get('vol_pct',0)*100:.2f}%"
                    )
                
                # Sleep until next 60s cycle
                elapsed = time.time() - loop_start
                sleep_time = max(5, 60 - elapsed)
                time.sleep(sleep_time)
                
            except KeyboardInterrupt:
                break
            except Exception as e:
                logger.error(f"Main loop error: {e}", exc_info=True)
                time.sleep(15)

    def run(self):
        self.running = True
        self.tg.system_start(PHASE, DRY_RUN, TRADE_SIZE_BTC)
        logger.info(f"AMSS v5.0 started | Phase {PHASE} | {'DRY RUN' if DRY_RUN else 'LIVE'}")
        
        try:
            self.main_loop()
        finally:
            logger.info("Bot stopped")
            self.api.cancel_all_orders(PRODUCT_ID)


if __name__ == "__main__":
    os.makedirs("logs", exist_ok=True)
    bot = AMSSBot()
    bot.run()
