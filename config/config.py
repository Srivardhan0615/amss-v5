"""
AMSS v5.0 - Adaptive Market Strategy System
Configuration File - Delta Exchange India BTCUSD Perpetual
"""

import os
from datetime import datetime

# ─────────────────────────────────────────────────────────────
# EXCHANGE SETTINGS
# ─────────────────────────────────────────────────────────────
DELTA_API_KEY = os.environ.get("DELTA_API_KEY", "YOUR_API_KEY")
DELTA_API_SECRET = os.environ.get("DELTA_API_SECRET", "YOUR_API_SECRET")
DELTA_BASE_URL = "https://api.india.delta.exchange"  # Production
# DELTA_BASE_URL = "https://testnet-api.delta.exchange"  # Testnet

SYMBOL = "BTCUSD"
PRODUCT_ID = 27  # BTCUSD Perpetual on Delta India

# ─────────────────────────────────────────────────────────────
# TELEGRAM SETTINGS
# ─────────────────────────────────────────────────────────────
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "YOUR_CHAT_ID")

# ─────────────────────────────────────────────────────────────
# TRADING MODE
# ─────────────────────────────────────────────────────────────
DRY_RUN = True          # Set False for live trading (Phase 3+)
PHASE = 2               # 1=Log Only, 2=Full Dry Run, 3=Micro Live, 4=Standard, 5=Scale
TRADE_SIZE_BTC = 0.001  # Phase 3 micro live - change to 0.01 for Phase 4

# ─────────────────────────────────────────────────────────────
# POSITION SIZING
# ─────────────────────────────────────────────────────────────
STANDARD_SIZE = 0.001       # Standard trade size BTC (Phase 2/3)
HIGH_CONF_SIZE = 0.002      # High-confidence size (Phase 2/3)
RECOVERY_SIZE = 0.001       # Recovery = same as standard size
UNCERTAIN_MM_SIZE = 0.001   # Uncertain mode MM (same as standard)
MAX_INVENTORY_BTC = 0.005   # Hard cap on MM inventory (5x standard size)

# ─────────────────────────────────────────────────────────────
# MARKET MAKING PARAMETERS
# ─────────────────────────────────────────────────────────────
BASE_SPREAD_PCT = 0.0013     # 0.13%
MIN_SPREAD_PCT = 0.0008      # 0.08% floor
MAX_SPREAD_PCT = 0.004       # 0.40% high vol auto
UNCERTAIN_SPREAD_MULT = 1.40 # 40% wider in uncertain mode
FUNDING_SKEW_THRESHOLD = 0.0003  # 0.03% - add extra skew
FUNDING_SKEW_EXTRA = 0.30    # 30% extra skew
MM_POSITION_TIMEOUT = 30 * 60   # 30 minutes in seconds
OBI_GATE_LOW = 0.25
OBI_GATE_HIGH = 0.65

# ─────────────────────────────────────────────────────────────
# TREND FOLLOWING PARAMETERS
# ─────────────────────────────────────────────────────────────
EMA_FAST = 8
EMA_SLOW = 21
EMA_MACRO = 55
OBI_TREND_LONG = 0.30
OBI_TREND_SHORT = 0.65
VOL_RATIO_THRESHOLD = 1.2    # 1.2x average volume (raised from 0.8)
VELOCITY_THRESHOLD = 0.0008  # 0.08% per candle
TREND_STOP_ATR_MULT = 1.5
TREND_TP_ATR_MULT = 3.0
TREND_TRAIL_ACTIVATE = 1.0   # ATR profit to activate trail
TREND_TRAIL_DIST = 0.5       # ATR trail distance
TREND_TIMEOUT = 240 * 60     # 240 min max hold (4 hours for 15m candles)

# ─────────────────────────────────────────────────────────────
# BREAKOUT PARAMETERS
# ─────────────────────────────────────────────────────────────
BB_SQUEEZE_PCT = 0.050       # 5.0% width = squeeze (per BTC research)
BB_SQUEEZE_CANDLES = 4       # Min candles in squeeze
BB_EXPANSION_PCT = 0.50      # 50% expansion in 1 candle
VOL_BREAKOUT_RATIO = 2.0     # 2x volume
ADX_BREAKOUT_MAX = 30        # ADX must be below 30
BREAKOUT_STOP_LIMIT_PCT = 0.0008   # 0.08% above trigger
BREAKOUT_CHASE_LIMIT_PCT = 0.0012  # 0.12% for chase
BREAKOUT_INITIAL_WAIT = 30   # seconds before chase
BREAKOUT_CHASE_WAIT = 60     # seconds for chase fill
BREAKOUT_TOTAL_WINDOW = 90   # Total fill window seconds
BREAKOUT_MIN_MOVE_FOR_CHASE = 0.0005  # 0.05% price move needed
BREAKOUT_STOP_LOSS_MULT = 0.60       # BB width × 0.60
BREAKOUT_TP_MULT = 2.00              # BB width × 2.00
BREAKOUT_TIMEOUT = 30 * 60           # 30 min max hold
BREAKOUT_MAX_SIZE = 0.001       # Same as standard size

# ─────────────────────────────────────────────────────────────
# RECOVERY / MEAN REVERSION PARAMETERS
# ─────────────────────────────────────────────────────────────
RSI_OVERSOLD = 28
RSI_OVERBOUGHT = 72
VWAP_DIST_MIN = 0.015        # 1.5% VWAP distance
ADX_RECOVERY_MAX = 25        # ADX absolute max
ADX_VEL_RECOVERY_MAX = 4     # ADX velocity max pts/hr
RECOVERY_STOP_ATR_MULT = 1.0
RECOVERY_HARD_STOP = 12.0    # $12 hard stop
RECOVERY_MAX_DAILY = 2       # Max 2 trades per day
RECOVERY_COOLDOWN = 30 * 60  # 30 min cooldown after loss
RECOVERY_TIMEOUT = 45 * 60   # 45 min max hold
RECOVERY_TARGET_PCT = 0.5    # 50% retracement to VWAP
MACRO_VOL_THRESHOLD = 0.15   # 15% 24h vol disables recovery
MACRO_VOL_DISABLE_HRS = 48   # Hours to disable after spike

# ─────────────────────────────────────────────────────────────
# NET DELTA LIMIT
# ─────────────────────────────────────────────────────────────
NET_DELTA_LIMIT_BTC = 0.02   # ±0.02 BTC max net exposure

# ─────────────────────────────────────────────────────────────
# OBI PARAMETERS
# ─────────────────────────────────────────────────────────────
OBI_CHECK_INTERVAL = 60      # Normal: 60s between checks
OBI_FAST_PRICE_PCT = 0.003   # 0.3% in 30s triggers 3-check
OBI_VERY_FAST_PCT = 0.005    # 0.5% in 60s = ignore OBI entirely
OBI_FAST_RESET_MINS = 10     # Reset to 2-check after 10min stability
OBI_DEAD_HOURS_START = 2     # 02:00 IST - disable OBI
OBI_DEAD_HOURS_END = 5       # 05:00 IST
UNCERTAIN_OBI_LOW = 0.25
UNCERTAIN_OBI_HIGH = 0.75

# ─────────────────────────────────────────────────────────────
# REGIME DETECTION THRESHOLDS
# ─────────────────────────────────────────────────────────────
REGIME_VOL_SIDEWAYS = 0.0015  # <0.15% per-candle vol for sideways
ATR_SIDEWAYS_MAX = 200       # <$200 ATR for sideways
EMA_FLAT_PCT = 0.0015        # <0.15% spread = flat (reduces flickering)
REGIME_VOL_TRENDING = 0.0015  # >0.15% per-candle vol for trending
EMA_UNCERTAIN_PCT = 0.002    # <0.2% = uncertain
VOL_UNCERTAIN_MIN = 0.001    # 0.1% min
VOL_UNCERTAIN_MAX = 0.003    # 0.3% max
REGIME_CONFIRM_CYCLES = 2    # Must confirm for 2 cycles

# ─────────────────────────────────────────────────────────────
# RISK MANAGEMENT LIMITS
# ─────────────────────────────────────────────────────────────
DAILY_LOSS_LIMIT = 60.0      # $60/day hard stop
WEEKLY_LOSS_LIMIT = 200.0    # $200/week hard stop
SESSION_LOSS_LIMIT = 20.0    # $20/2hr session loss
CONSEC_LOSS_DAYS_LIMIT = 3   # 3 days = 48hr pause
MM_SINGLE_LOSS_LIMIT = 20.0
TREND_SINGLE_LOSS_LIMIT = 15.0
BREAKOUT_SINGLE_LOSS_LIMIT = 18.0
RECOVERY_SINGLE_LOSS_LIMIT = 12.0
VOL_HIGH_THRESHOLD = 0.05    # 5-8% = high vol mode
VOL_EMERGENCY = 0.08         # >8% = emergency stop
TOXIC_FLOW_SAME_DIR = 2      # 2 same-dir MM fills = pause
TOXIC_FLOW_PAUSE = 10 * 60   # 10 min pause
SESSION_WINDOW = 2 * 60 * 60 # 2 hours in seconds

# ─────────────────────────────────────────────────────────────
# FUNDING SETTLEMENT
# ─────────────────────────────────────────────────────────────
# Delta India: 05:30, 13:30, 21:30 IST
FUNDING_TIMES_IST = [(5, 30), (13, 30), (21, 30)]
FUNDING_SQUARE_MINS = 70     # T-70 normal
FUNDING_SQUARE_MACRO_MINS = 90  # T-90 on macro event days
FUNDING_EXTREME_PCT = 0.001  # 0.10%/8h
FUNDING_VOL_PCT = 0.0003     # 0.03% change triggers skew

# ─────────────────────────────────────────────────────────────
# OPTIONS EXPIRY CALENDAR - UPDATE MONTHLY
# Last Friday of each month, 08:00 UTC = 13:30 IST
# ─────────────────────────────────────────────────────────────
OPTIONS_EXPIRY_DATES_2026 = [
    datetime(2026, 1, 30),   # Last Friday Jan
    datetime(2026, 2, 27),
    datetime(2026, 3, 27),
    datetime(2026, 4, 24),
    datetime(2026, 5, 29),
    datetime(2026, 6, 26),
    datetime(2026, 7, 31),
    datetime(2026, 8, 28),
    datetime(2026, 9, 25),
    datetime(2026, 10, 30),
    datetime(2026, 11, 27),
    datetime(2026, 12, 25),
]
OPTIONS_EXPIRY_WINDOW_MINS = 120  # ±2 hours

# ─────────────────────────────────────────────────────────────
# UNCERTAIN MODE ALERT
# ─────────────────────────────────────────────────────────────
UNCERTAIN_ALERT_HOURS = 4    # Alert if uncertain >4 hours

# ─────────────────────────────────────────────────────────────
# INDICATORS
# ─────────────────────────────────────────────────────────────
ATR_PERIOD = 14
RSI_PERIOD = 14
BB_PERIOD = 20
BB_STD = 2.0
ADX_PERIOD = 14
ADX_TREND_MIN = 25           # Minimum ADX for trend entry
CANDLE_MINUTES = 15
CANDLE_LOOKBACK = 200        # How many candles to load
ADX_VEL_CANDLES = 4          # 4 × 15min = 1 hour

# ─── SESSION CONTROL ────────────────────────────────────────────
SESSION_MM_ONLY_START = 0      # 00:00 IST - MM only
SESSION_MM_ONLY_END = 8        # 08:00 IST
SESSION_ALL_START = 12         # 12:00 IST - all modules
SESSION_ALL_END = 24           # 24:00 IST
