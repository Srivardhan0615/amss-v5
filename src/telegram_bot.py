"""
AMSS v5.0 - Telegram Notification Module
Sends detailed trade alerts, regime changes, and system status
"""

import requests
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger("AMSS.Telegram")


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str):
        self.token = token
        self.chat_id = chat_id
        self.base_url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.enabled = bool(token and chat_id and token != "YOUR_TELEGRAM_BOT_TOKEN")

    def send(self, message: str, parse_mode: str = "HTML") -> bool:
        if not self.enabled:
            logger.info(f"[TELEGRAM DISABLED] {message[:100]}")
            return False
        try:
            resp = requests.post(self.base_url, json={
                "chat_id": self.chat_id,
                "text": message,
                "parse_mode": parse_mode
            }, timeout=10)
            if resp.status_code != 200:
                logger.error(f"Telegram error: {resp.text}")
                return False
            return True
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False

    def _ts(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S IST")

    # ─── REGIME ALERTS ──────────────────────────────────────────────
    def regime_change(self, prev: str, curr: str, indicators: dict):
        vol = indicators.get("vol_pct", 0) * 100
        atr = indicators.get("atr", 0)
        ema_spread = indicators.get("ema_spread_pct", 0) * 100
        obi = indicators.get("obi", 0.5)
        adx = indicators.get("adx", 0)

        emoji = {
            "SIDEWAYS": "🔵", "TRENDING": "🟢", "BREAKOUT": "🔴",
            "RECOVERY": "🟡", "UNCERTAIN": "⚪", "EMERGENCY": "🚨"
        }
        e = emoji.get(curr, "❓")
        msg = (
            f"{e} <b>REGIME CHANGE</b> {e}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"📊 <b>{prev}</b> ➜ <b>{curr}</b>\n\n"
            f"<b>Indicator Snapshot:</b>\n"
            f"  📈 Volatility: {vol:.2f}%\n"
            f"  📐 ATR: ${atr:.2f}\n"
            f"  〰️ EMA 8/21 Spread: {ema_spread:.3f}%\n"
            f"  ⚖️ OBI: {obi:.3f}\n"
            f"  📊 ADX: {adx:.1f}\n\n"
            f"<b>Active Module:</b> {curr} strategy now engaging"
        )
        self.send(msg)

    # ─── TRADE ENTRY ALERTS ─────────────────────────────────────────
    def trade_entry(self, module: str, side: str, size: float, entry_price: float,
                    stop: float, target: float, indicators: dict, dry_run: bool):
        mode = "🔵 DRY RUN" if dry_run else "🔴 LIVE TRADE"
        side_emoji = "📗 LONG" if side == "buy" else "📕 SHORT"
        
        rr = abs(target - entry_price) / abs(entry_price - stop) if abs(entry_price - stop) > 0 else 0
        risk_usd = abs(entry_price - stop) * size
        reward_usd = abs(target - entry_price) * size
        
        extra = ""
        if module == "MARKET_MAKING":
            extra = (
                f"  📦 Inventory Skew: {indicators.get('skew', 0)*100:.2f}%\n"
                f"  💱 Spread: {indicators.get('spread_pct', 0)*100:.3f}%\n"
                f"  🏦 Funding Rate: {indicators.get('funding', 0)*100:.4f}%\n"
            )
        elif module == "TREND":
            obi = indicators.get("obi", 0)
            checks = indicators.get("obi_checks", 2)
            extra = (
                f"  ⚖️ OBI: {obi:.3f} ({checks}-check confirmed)\n"
                f"  📈 EMA Cross: ✅\n"
                f"  📊 ADX: {indicators.get('adx', 0):.1f}\n"
                f"  🔊 Vol Ratio: {indicators.get('vol_ratio', 0):.2f}x\n"
                f"  ⚡ Price Velocity: {indicators.get('velocity', 0)*100:.3f}%/candle\n"
                f"  🧲 EMA-55 Aligned: ✅\n"
            )
        elif module == "BREAKOUT":
            extra = (
                f"  📦 BB Width: {indicators.get('bb_width', 0)*100:.3f}%\n"
                f"  🔊 Vol Ratio: {indicators.get('vol_ratio', 0):.2f}x\n"
                f"  ⚖️ OBI Spike: ✅\n"
                f"  📊 ADX: {indicators.get('adx', 0):.1f}\n"
                f"  🎯 Entry Type: {indicators.get('entry_type', 'STOP-LIMIT')}\n"
            )
        elif module == "RECOVERY":
            extra = (
                f"  📉 RSI: {indicators.get('rsi', 0):.1f}\n"
                f"  📏 VWAP Dist: {indicators.get('vwap_dist', 0)*100:.2f}%\n"
                f"  📊 ADX: {indicators.get('adx', 0):.1f} (vel: {indicators.get('adx_vel', 0):.1f}pts/hr)\n"
                f"  🌊 24h Vol: {indicators.get('vol_24h', 0)*100:.2f}%\n"
            )

        msg = (
            f"⚡ <b>{module} TRADE ENTRY</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"🎭 Mode: {mode}\n"
            f"📊 Module: <b>{module}</b>\n"
            f"🎯 Direction: <b>{side_emoji}</b>\n"
            f"💎 Size: <b>{size:.4f} BTC</b>\n\n"
            f"<b>Price Levels:</b>\n"
            f"  🟢 Entry: <b>${entry_price:,.2f}</b>\n"
            f"  🔴 Stop Loss: ${stop:,.2f} (Risk: ${risk_usd:.2f})\n"
            f"  🎯 Target: ${target:,.2f} (Reward: ${reward_usd:.2f})\n"
            f"  📐 Risk/Reward: 1:{rr:.2f}\n\n"
            f"<b>Signal Confirmations:</b>\n"
            f"{extra}"
            f"\n🔒 Net Delta after entry: {indicators.get('net_delta', 0):.4f} BTC"
        )
        self.send(msg)

    # ─── TRADE EXIT ALERTS ─────────────────────────────────────────
    def trade_exit(self, module: str, side: str, size: float, entry: float,
                   exit_price: float, reason: str, pnl_usd: float, dry_run: bool, duration_mins: float):
        mode = "🔵 DRY RUN" if dry_run else "🔴 LIVE"
        pnl_emoji = "✅" if pnl_usd > 0 else "❌"
        pnl_str = f"+${pnl_usd:.2f}" if pnl_usd > 0 else f"-${abs(pnl_usd):.2f}"

        msg = (
            f"{pnl_emoji} <b>{module} TRADE CLOSED</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"🎭 Mode: {mode}\n"
            f"📊 Module: <b>{module}</b>\n"
            f"🎯 Side: {'LONG' if side == 'buy' else 'SHORT'}\n"
            f"💎 Size: {size:.4f} BTC\n\n"
            f"<b>Trade Summary:</b>\n"
            f"  📥 Entry: ${entry:,.2f}\n"
            f"  📤 Exit: ${exit_price:,.2f}\n"
            f"  📝 Reason: <b>{reason}</b>\n"
            f"  ⏱️ Duration: {duration_mins:.0f} min\n"
            f"  💰 Net P&L: <b>{pnl_str}</b>\n"
        )
        self.send(msg)

    # ─── MM FILL ALERTS ─────────────────────────────────────────────
    def mm_fill(self, side: str, size: float, fill_price: float, spread_pct: float,
                inventory: float, max_inventory: float, dry_run: bool):
        mode = "🔵 DRY RUN" if dry_run else "🔴 LIVE"
        inv_pct = abs(inventory) / max_inventory * 100 if max_inventory > 0 else 0
        msg = (
            f"🏪 <b>MM FILL</b> | {mode}\n"
            f"  📅 {self._ts()}\n"
            f"  {'📗' if side == 'buy' else '📕'} {side.upper()} {size:.4f} BTC @ ${fill_price:,.2f}\n"
            f"  💱 Spread: {spread_pct*100:.3f}%\n"
            f"  📦 Inventory: {inventory:+.4f} BTC ({inv_pct:.0f}% of cap)\n"
        )
        self.send(msg)

    # ─── RISK ALERTS ─────────────────────────────────────────────────
    def risk_alert(self, alert_type: str, value: float, limit: float, action: str):
        msg = (
            f"🚨 <b>RISK ALERT: {alert_type}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"  ⚠️ Current: {value:.2f}\n"
            f"  🔒 Limit: {limit:.2f}\n"
            f"  🛑 Action: <b>{action}</b>\n"
        )
        self.send(msg)

    def emergency_stop(self, reason: str, vol_pct: float, positions_closed: int):
        msg = (
            f"🚨🚨🚨 <b>EMERGENCY STOP ACTIVATED</b> 🚨🚨🚨\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"🔥 Reason: <b>{reason}</b>\n"
            f"📊 24h Volatility: {vol_pct*100:.2f}%\n"
            f"📦 Positions Closed: {positions_closed}\n"
            f"⏸️ ALL TRADING HALTED - Manual review required\n"
        )
        self.send(msg)

    def daily_loss_halt(self, daily_pnl: float, limit: float):
        msg = (
            f"🛑 <b>DAILY LOSS LIMIT HIT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"  💸 Today's P&L: -${abs(daily_pnl):.2f}\n"
            f"  🔒 Limit: -${limit:.2f}\n"
            f"  ⏸️ Trading halted until tomorrow 06:00 IST\n"
        )
        self.send(msg)

    def weekly_loss_halt(self, weekly_pnl: float, limit: float):
        msg = (
            f"🛑 <b>WEEKLY LOSS LIMIT HIT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"  💸 Week's P&L: -${abs(weekly_pnl):.2f}\n"
            f"  🔒 Limit: -${limit:.2f}\n"
            f"  ⏸️ Trading halted until Monday 06:00 IST\n"
        )
        self.send(msg)

    def consec_loss_pause(self, days: int, daily_pnls: list):
        pnl_str = "\n".join([f"  Day {i+1}: ${p:.2f}" for i, p in enumerate(daily_pnls)])
        msg = (
            f"⏸️ <b>3 CONSECUTIVE LOSS DAY PAUSE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"  📉 Loss Days: {days}\n"
            f"<b>Recent P&Ls:</b>\n{pnl_str}\n"
            f"  ⏱️ 48-hour pause. Manual review mandatory.\n"
        )
        self.send(msg)

    def net_delta_blocked(self, module: str, side: str, current_delta: float, would_be: float, limit: float):
        msg = (
            f"🔒 <b>NET DELTA BLOCKED</b>\n"
            f"  📅 {self._ts()}\n"
            f"  📊 Module: {module} | Side: {side.upper()}\n"
            f"  📐 Current Net Delta: {current_delta:+.4f} BTC\n"
            f"  ⚠️ Would Become: {would_be:+.4f} BTC\n"
            f"  🔒 Limit: ±{limit:.4f} BTC → <b>TRADE BLOCKED</b>\n"
        )
        self.send(msg)

    # ─── DAILY SUMMARY ──────────────────────────────────────────────
    def daily_summary(self, stats: dict):
        pnl = stats.get("daily_pnl", 0)
        pnl_str = f"+${pnl:.2f}" if pnl >= 0 else f"-${abs(pnl):.2f}"
        emoji = "✅" if pnl >= 0 else "❌"

        msg = (
            f"{emoji} <b>DAILY SUMMARY</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"💰 <b>Net P&L: {pnl_str}</b>\n\n"
            f"<b>By Module:</b>\n"
            f"  🏪 MM: ${stats.get('mm_pnl', 0):.2f} ({stats.get('mm_trades', 0)} trades)\n"
            f"  📈 Trend: ${stats.get('trend_pnl', 0):.2f} ({stats.get('trend_trades', 0)} trades)\n"
            f"  💥 Breakout: ${stats.get('bo_pnl', 0):.2f} ({stats.get('bo_trades', 0)} trades)\n"
            f"  🔄 Recovery: ${stats.get('rec_pnl', 0):.2f} ({stats.get('rec_trades', 0)} trades)\n\n"
            f"<b>Regime Distribution:</b>\n"
            f"  🔵 Sideways: {stats.get('sideways_pct', 0):.0f}%\n"
            f"  🟢 Trending: {stats.get('trending_pct', 0):.0f}%\n"
            f"  🔴 Breakout: {stats.get('breakout_pct', 0):.0f}%\n"
            f"  🟡 Recovery: {stats.get('recovery_pct', 0):.0f}%\n"
            f"  ⚪ Uncertain: {stats.get('uncertain_pct', 0):.0f}%\n\n"
            f"<b>Risk Metrics:</b>\n"
            f"  🎯 Win Rate: {stats.get('win_rate', 0)*100:.1f}%\n"
            f"  📐 Regime Accuracy: {stats.get('regime_accuracy', 0)*100:.1f}%\n"
            f"  📦 Max Inventory: {stats.get('max_inventory', 0):.4f} BTC\n"
            f"  🔒 Net Delta Blocks: {stats.get('delta_blocks', 0)}\n"
            f"  📊 Weekly P&L: ${stats.get('weekly_pnl', 0):.2f}\n"
        )
        self.send(msg)

    # ─── SPECIAL ALERTS ─────────────────────────────────────────────
    def uncertain_duration_alert(self, hours: float):
        msg = (
            f"⚠️ <b>UNCERTAIN MODE EXTENDED</b>\n"
            f"📅 {self._ts()}\n"
            f"  ⏱️ Duration: {hours:.1f} hours\n"
            f"  🔍 Manual indicator review recommended!\n"
            f"  Check: EMA spread, OBI readings, Vol levels\n"
        )
        self.send(msg)

    def options_expiry_alert(self, window_start: str, window_end: str):
        msg = (
            f"📅 <b>OPTIONS EXPIRY WINDOW</b>\n"
            f"  ⏰ Window: {window_start} - {window_end} IST\n"
            f"  🚫 OBI DISABLED | Directional trades BLOCKED\n"
            f"  🏪 MM continues at UNCERTAIN parameters (50% size)\n"
            f"  ⚠️ Tightening stops on open positions to 0.8×ATR\n"
        )
        self.send(msg)

    def macro_vol_guard(self, vol_24h: float, disable_until: str):
        msg = (
            f"🌊 <b>MACRO VOL GUARD ACTIVATED</b>\n"
            f"📅 {self._ts()}\n"
            f"  📊 24h Vol: {vol_24h*100:.2f}% (>15% threshold)\n"
            f"  🔒 Recovery module DISABLED for 48 hours\n"
            f"  ⏰ Re-enable check at: {disable_until}\n"
        )
        self.send(msg)

    def funding_alert(self, rate: float, side: str, action: str):
        msg = (
            f"💱 <b>FUNDING ALERT</b>\n"
            f"📅 {self._ts()}\n"
            f"  📊 Rate: {rate*100:.4f}% (vs position: {side})\n"
            f"  🛠️ Action: {action}\n"
        )
        self.send(msg)

    def system_start(self, phase: int, dry_run: bool, trade_size: float):
        mode = "DRY RUN" if dry_run else "LIVE TRADING"
        msg = (
            f"🚀 <b>AMSS v5.0 STARTED</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {self._ts()}\n"
            f"  📊 Phase: {phase}\n"
            f"  🎭 Mode: <b>{mode}</b>\n"
            f"  💎 Trade Size: {trade_size} BTC\n"
            f"  🎯 Symbol: BTCUSD Perpetual (Delta India)\n"
            f"  ✅ All modules initialized\n"
            f"  🔒 Net Delta Limit: ±0.02 BTC\n"
        )
        self.send(msg)

    def breakout_chase(self, trigger_price: float, orig_limit: float, chase_limit: float, move_pct: float):
        msg = (
            f"🏃 <b>BREAKOUT CHASE-LIMIT</b>\n"
            f"📅 {self._ts()}\n"
            f"  📌 Trigger: ${trigger_price:,.2f}\n"
            f"  ❌ Original limit missed (+0.08%: ${orig_limit:,.2f})\n"
            f"  ⚡ Price moved: {move_pct*100:.3f}% in direction\n"
            f"  🏃 Chase limit placed at +0.12%: ${chase_limit:,.2f}\n"
            f"  ⏱️ 60s fill window remaining\n"
        )
        self.send(msg)

    def breakout_skipped(self, reason: str, trigger_price: float):
        msg = (
            f"⏭️ <b>BREAKOUT SKIPPED</b>\n"
            f"📅 {self._ts()}\n"
            f"  📌 Trigger Price: ${trigger_price:,.2f}\n"
            f"  📝 Reason: {reason}\n"
            f"  ✅ Correct behaviour - no market order used\n"
        )
        self.send(msg)
