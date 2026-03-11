"""
AMSS v5.0 - Risk Management Module
17-Layer risk stack enforcement
"""

import logging
import time
from datetime import datetime, timezone
import pytz

logger = logging.getLogger("AMSS.Risk")
IST = pytz.timezone("Asia/Kolkata")


class RiskManager:
    def __init__(self, config, telegram):
        self.cfg = config
        self.tg = telegram
        
        # P&L tracking
        self.daily_pnl = 0.0
        self.weekly_pnl = 0.0
        self.session_pnl = 0.0
        self.session_start = time.time()
        self.daily_start = time.time()
        self.last_day = datetime.now(IST).date()
        
        # Loss day tracking
        self.daily_pnl_history = []  # Last 7 days
        self.consec_loss_days = 0
        
        # Halt flags
        self.daily_halted = False
        self.weekly_halted = False
        self.emergency_halted = False
        self.consec_loss_halted = False
        self.consec_loss_resume_time = None
        self.session_halted = False
        self.session_halt_until = None
        
        # Module-level tracking
        self.mm_same_dir_fills = []  # Toxic flow tracking
        self.mm_toxic_pause_until = None
        
        # Macro vol guard
        self.macro_vol_guard_until = None
        
        # Net delta tracking
        self.open_positions = {}  # {pos_id: {"side": "buy/sell", "size": float}}
        
        # Trade P&L tracking
        self.all_trades = []

    def _ist_now(self):
        return datetime.now(IST)

    def reset_if_new_day(self):
        now_day = self._ist_now().date()
        if now_day != self.last_day:
            # Record yesterday P&L
            self.daily_pnl_history.append(self.daily_pnl)
            if len(self.daily_pnl_history) > 7:
                self.daily_pnl_history.pop(0)
            
            # Check consecutive loss days (only negative REALISED P&L counts)
            if self.daily_pnl < 0:
                self.consec_loss_days += 1
            else:
                self.consec_loss_days = 0
            
            if self.consec_loss_days >= self.cfg.CONSEC_LOSS_DAYS_LIMIT:
                self.consec_loss_halted = True
                self.consec_loss_resume_time = None  # Manual only
                self.tg.consec_loss_pause(self.consec_loss_days, self.daily_pnl_history[-3:])
                logger.warning(f"3 consecutive loss days - 48hr pause activated")
            
            self.daily_pnl = 0.0
            self.daily_halted = False
            self.session_halted = False
            self.session_pnl = 0.0
            self.session_start = time.time()
            self.last_day = now_day

    def reset_weekly(self):
        self.weekly_pnl = 0.0
        self.weekly_halted = False

    def get_net_delta(self) -> float:
        net = 0.0
        for pos in self.open_positions.values():
            if pos["side"] == "buy":
                net += pos["size"]
            else:
                net -= pos["size"]
        return net

    def can_trade(self, module: str = "ANY") -> tuple:
        """Returns (can_trade, reason)"""
        self.reset_if_new_day()
        
        if self.emergency_halted:
            return False, "EMERGENCY_HALT"
        if self.weekly_halted:
            return False, "WEEKLY_LOSS_LIMIT"
        if self.daily_halted:
            return False, "DAILY_LOSS_LIMIT"
        if self.consec_loss_halted:
            return False, "CONSEC_LOSS_PAUSE"
        if self.session_halted:
            if self.session_halt_until and time.time() < self.session_halt_until:
                return False, "SESSION_HALT"
            else:
                self.session_halted = False
        if module == "MM" and self.mm_toxic_pause_until and time.time() < self.mm_toxic_pause_until:
            return False, "TOXIC_FLOW_PAUSE"
        
        return True, "OK"

    def check_net_delta(self, module: str, side: str, size: float) -> tuple:
        """Check if trade would exceed net delta limit. Returns (allowed, would_be_delta)"""
        current = self.get_net_delta()
        delta_change = size if side == "buy" else -size
        new_delta = current + delta_change
        
        if abs(new_delta) > self.cfg.NET_DELTA_LIMIT_BTC:
            self.tg.net_delta_blocked(module, side, current, new_delta, self.cfg.NET_DELTA_LIMIT_BTC)
            return False, new_delta
        return True, new_delta

    def register_position(self, pos_id: str, side: str, size: float):
        self.open_positions[pos_id] = {"side": side, "size": size}

    def close_position(self, pos_id: str):
        return self.open_positions.pop(pos_id, None)

    def record_trade_pnl(self, module: str, pnl: float, is_realised: bool = True):
        """Record trade result and check limits"""
        self.all_trades.append({
            "module": module, "pnl": pnl, "realised": is_realised, "time": time.time()
        })
        
        if not is_realised:
            return
        
        self.daily_pnl += pnl
        self.weekly_pnl += pnl
        self.session_pnl += pnl
        
        # Track per-module stats for daily summary
        module_key = module.upper()
        if module_key == "MM":
            self.mm_pnl = getattr(self, "mm_pnl", 0) + pnl
            self.mm_trades = getattr(self, "mm_trades", 0) + 1
        elif module_key == "TREND":
            self.trend_pnl = getattr(self, "trend_pnl", 0) + pnl
            self.trend_trades = getattr(self, "trend_trades", 0) + 1
        elif module_key == "BREAKOUT":
            self.bo_pnl = getattr(self, "bo_pnl", 0) + pnl
            self.bo_trades = getattr(self, "bo_trades", 0) + 1
        elif module_key == "RECOVERY":
            self.rec_pnl = getattr(self, "rec_pnl", 0) + pnl
            self.rec_trades = getattr(self, "rec_trades", 0) + 1
        
        # Layer 2: Weekly loss limit
        if self.weekly_pnl <= -self.cfg.WEEKLY_LOSS_LIMIT and not self.weekly_halted:
            self.weekly_halted = True
            self.tg.weekly_loss_halt(self.weekly_pnl, self.cfg.WEEKLY_LOSS_LIMIT)
            logger.critical(f"WEEKLY LOSS LIMIT HIT: ${self.weekly_pnl:.2f}")
        
        # Layer 3: Daily loss limit
        if self.daily_pnl <= -self.cfg.DAILY_LOSS_LIMIT and not self.daily_halted:
            self.daily_halted = True
            self.tg.daily_loss_halt(self.daily_pnl, self.cfg.DAILY_LOSS_LIMIT)
            logger.critical(f"DAILY LOSS LIMIT HIT: ${self.daily_pnl:.2f}")
        
        # Layer 6: Session loss ($20/2hr)
        if (time.time() - self.session_start) <= self.cfg.SESSION_WINDOW:
            if self.session_pnl <= -self.cfg.SESSION_LOSS_LIMIT and not self.session_halted:
                self.session_halted = True
                self.session_halt_until = time.time() + self.cfg.SESSION_WINDOW
                self.tg.risk_alert("SESSION_LOSS", abs(self.session_pnl),
                                   self.cfg.SESSION_LOSS_LIMIT, "2hr pause")
                logger.warning(f"Session loss limit: ${self.session_pnl:.2f}")
        else:
            self.session_pnl = 0.0
            self.session_start = time.time()
        
        # Module-specific loss limits
        single_limits = {
            "MM": self.cfg.MM_SINGLE_LOSS_LIMIT,
            "TREND": self.cfg.TREND_SINGLE_LOSS_LIMIT,
            "BREAKOUT": self.cfg.BREAKOUT_SINGLE_LOSS_LIMIT,
            "RECOVERY": self.cfg.RECOVERY_SINGLE_LOSS_LIMIT
        }
        limit = single_limits.get(module)
        if limit and pnl <= -limit:
            self.tg.risk_alert(f"{module}_SINGLE_LOSS", abs(pnl), limit,
                               f"Force close + cooldown")
            logger.warning(f"{module} single trade loss limit: ${pnl:.2f}")

    def check_emergency(self, vol_24h: float) -> bool:
        """Layer 1: Emergency vol check"""
        if vol_24h and vol_24h > self.cfg.VOL_EMERGENCY:
            if not self.emergency_halted:
                self.emergency_halted = True
                self.tg.emergency_stop(
                    f"24h Vol {vol_24h*100:.1f}% > {self.cfg.VOL_EMERGENCY*100:.0f}% limit",
                    vol_24h, len(self.open_positions)
                )
            return True
        return False

    def check_macro_vol_guard(self, vol_24h: float) -> bool:
        """Returns True if recovery is disabled by macro vol guard"""
        if vol_24h and vol_24h > self.cfg.MACRO_VOL_THRESHOLD:
            if not self.macro_vol_guard_until:
                import time
                self.macro_vol_guard_until = time.time() + self.cfg.MACRO_VOL_DISABLE_HRS * 3600
                resume_str = datetime.fromtimestamp(self.macro_vol_guard_until, IST).strftime("%Y-%m-%d %H:%M")
                self.tg.macro_vol_guard(vol_24h, resume_str)
                logger.warning(f"Macro vol guard activated: {vol_24h*100:.2f}%")
        
        if self.macro_vol_guard_until:
            if time.time() < self.macro_vol_guard_until:
                return True
            else:
                self.macro_vol_guard_until = None
        return False

    def record_mm_fill(self, side: str):
        """Track for toxic flow detection"""
        self.mm_same_dir_fills.append((time.time(), side))
        # Keep last 5 fills
        self.mm_same_dir_fills = self.mm_same_dir_fills[-5:]
        
        # Check last 2 fills
        if len(self.mm_same_dir_fills) >= 2:
            last2 = [s for _, s in self.mm_same_dir_fills[-2:]]
            if len(set(last2)) == 1:  # Same direction
                self.mm_toxic_pause_until = time.time() + self.cfg.TOXIC_FLOW_PAUSE
                self.tg.risk_alert("TOXIC_FLOW", 2, 2, "10min MM pause")
                logger.info("Toxic flow detected - MM paused 10min")
                # Force MM fill cooldown to block slip-through fill
                if hasattr(self, "_mm_ref") and self._mm_ref:
                    self._mm_ref.last_fill_time = time.time()

    def activate_emergency(self, reason: str, vol_24h: float):
        self.emergency_halted = True
        self.tg.emergency_stop(reason, vol_24h, len(self.open_positions))

    def get_summary(self) -> dict:
        trades = self.all_trades
        wins = [t for t in trades if t["pnl"] > 0]
        return {
            "daily_pnl": self.daily_pnl,
            "weekly_pnl": self.weekly_pnl,
            "total_trades": len(trades),
            "win_rate": len(wins) / len(trades) if trades else 0,
            "net_delta": self.get_net_delta(),
            "open_positions": len(self.open_positions),
            "halted": self.daily_halted or self.weekly_halted or self.emergency_halted
        }
