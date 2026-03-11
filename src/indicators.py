"""
AMSS v5.0 - Technical Indicators Engine
Computes all indicators needed for regime detection and trading signals
"""

import math
import logging
from typing import List, Optional, Tuple
from collections import deque

logger = logging.getLogger("AMSS.Indicators")


def _ema_from_list(values: List[float], period: int) -> List[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    result = [sum(values[:period]) / period]
    for v in values[period:]:
        result.append(v * k + result[-1] * (1 - k))
    return result


def compute_ema(closes: List[float], period: int) -> Optional[float]:
    emas = _ema_from_list(closes, period)
    return emas[-1] if emas else None


def compute_ema_series(closes: List[float], period: int) -> List[float]:
    return _ema_from_list(closes, period)


def compute_atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i-1]), abs(lows[i] - closes[i-1]))
        trs.append(tr)
    if len(trs) < period:
        return None
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def compute_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def compute_bollinger(closes: List[float], period: int = 20, std_mult: float = 2.0) -> Optional[Tuple[float, float, float]]:
    """Returns (upper, middle, lower)"""
    if len(closes) < period:
        return None
    recent = closes[-period:]
    mid = sum(recent) / period
    variance = sum((c - mid) ** 2 for c in recent) / period
    std = math.sqrt(variance)
    return mid + std_mult * std, mid, mid - std_mult * std


def compute_bb_width_pct(closes: List[float], period: int = 20, std_mult: float = 2.0) -> Optional[float]:
    bb = compute_bollinger(closes, period, std_mult)
    if not bb:
        return None
    upper, mid, lower = bb
    if mid == 0:
        return None
    return (upper - lower) / mid


def compute_adx(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period * 2:
        return None
    plus_dm, minus_dm, trs = [], [], []
    for i in range(1, len(closes)):
        h_diff = highs[i] - highs[i-1]
        l_diff = lows[i-1] - lows[i]
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i-1]), abs(lows[i] - closes[i-1]))
        trs.append(tr)
        plus_dm.append(h_diff if h_diff > l_diff and h_diff > 0 else 0)
        minus_dm.append(l_diff if l_diff > h_diff and l_diff > 0 else 0)
    
    def smooth(arr, p):
        s = [sum(arr[:p])]
        for x in arr[p:]:
            s.append(s[-1] - s[-1]/p + x)
        return s
    
    satr = smooth(trs, period)
    spdm = smooth(plus_dm, period)
    sndm = smooth(minus_dm, period)
    
    dxs = []
    for i in range(len(satr)):
        if satr[i] == 0:
            continue
        pdi = 100 * spdm[i] / satr[i]
        ndi = 100 * sndm[i] / satr[i]
        denom = pdi + ndi
        if denom == 0:
            continue
        dx = 100 * abs(pdi - ndi) / denom
        dxs.append(dx)
    
    if len(dxs) < period:
        return None
    adx = sum(dxs[:period]) / period
    for dx in dxs[period:]:
        adx = (adx * (period - 1) + dx) / period
    return adx


def compute_adx_velocity(highs: List[float], lows: List[float], closes: List[float],
                          period: int = 14, vel_candles: int = 12) -> Optional[float]:
    """ADX velocity in points per hour (12 candles × 5min = 1hr)"""
    if len(closes) < period * 2 + vel_candles:
        return None
    adx_now = compute_adx(highs, lows, closes, period)
    adx_prev = compute_adx(highs[:-vel_candles], lows[:-vel_candles], closes[:-vel_candles], period)
    if adx_now is None or adx_prev is None:
        return None
    return adx_now - adx_prev  # Points per hour (vel_candles = 12 × 5min)


def compute_vwap(highs: List[float], lows: List[float], closes: List[float], volumes: List[float]) -> Optional[float]:
    if not volumes or sum(volumes) == 0:
        return None
    typical = [(h + l + c) / 3 for h, l, c in zip(highs, lows, closes)]
    tpv = sum(t * v for t, v in zip(typical, volumes))
    return tpv / sum(volumes)


def compute_volatility(closes: List[float], lookback: int = 20) -> Optional[float]:
    """Returns volatility as decimal (e.g., 0.02 = 2%)"""
    if len(closes) < lookback + 1:
        return None
    returns = [abs(closes[i] - closes[i-1]) / closes[i-1] for i in range(-lookback, 0)]
    return sum(returns) / len(returns)


def compute_volume_ratio(volumes: List[float], lookback: int = 20) -> Optional[float]:
    if len(volumes) < lookback + 1:
        return None
    avg = sum(volumes[-lookback-1:-1]) / lookback
    if avg == 0:
        return None
    return volumes[-1] / avg


def compute_price_velocity(closes: List[float], candles: int = 3) -> Optional[float]:
    """Average abs price change per candle over last N candles"""
    if len(closes) < candles + 1:
        return None
    changes = [abs(closes[-i] - closes[-i-1]) / closes[-i-1] for i in range(1, candles+1)]
    return sum(changes) / len(changes)


def compute_price_velocity_signed(closes: List[float], candles: int = 3) -> Optional[float]:
    """Signed velocity - positive = up"""
    if len(closes) < candles + 1:
        return None
    changes = [(closes[-i] - closes[-i-1]) / closes[-i-1] for i in range(1, candles+1)]
    return sum(changes) / len(changes)


class IndicatorEngine:
    """Main indicator computation engine - processes candles and returns all signals"""
    
    def __init__(self):
        self.candles = []
        
    def update(self, candles: List[dict]) -> Optional[dict]:
        """Compute all indicators from candle data"""
        if len(candles) < 60:
            logger.warning(f"Not enough candles: {len(candles)}")
            return None
        
        try:
            opens = [float(c["open"]) for c in candles]
            highs = [float(c["high"]) for c in candles]
            lows = [float(c["low"]) for c in candles]
            closes = [float(c["close"]) for c in candles]
            volumes = [float(c.get("volume", 0)) for c in candles]
            
            ema8 = compute_ema(closes, 8)
            ema21 = compute_ema(closes, 21)
            ema55 = compute_ema(closes, 55)
            
            ema8_prev = compute_ema(closes[:-1], 8)
            ema21_prev = compute_ema(closes[:-1], 21)
            
            atr = compute_atr(highs, lows, closes, 14)
            rsi = compute_rsi(closes, 14)
            adx = compute_adx(highs, lows, closes, 14)
            adx_vel = compute_adx_velocity(highs, lows, closes, 14, 12)
            
            bb = compute_bollinger(closes, 20, 2.0)
            bb_upper, bb_mid, bb_lower = bb if bb else (None, None, None)
            bb_width = compute_bb_width_pct(closes, 20, 2.0)
            
            vwap = compute_vwap(highs, lows, closes, volumes)
            vol_pct = compute_volatility(closes, 20)
            vol_ratio = compute_volume_ratio(volumes, 20)
            velocity = compute_price_velocity(closes, 3)
            velocity_signed = compute_price_velocity_signed(closes, 3)
            
            price = closes[-1]
            
            ema_spread_pct = abs(ema8 - ema21) / ema21 if (ema8 and ema21 and ema21 > 0) else 0
            vwap_dist = abs(price - vwap) / vwap if (vwap and vwap > 0) else 0
            
            # EMA cross detection
            ema_cross_up = (ema8 > ema21) and (ema8_prev <= ema21_prev) if all([ema8, ema21, ema8_prev, ema21_prev]) else False
            ema_cross_down = (ema8 < ema21) and (ema8_prev >= ema21_prev) if all([ema8, ema21, ema8_prev, ema21_prev]) else False
            
            # BB squeeze detection (last 4 candles all narrow)
            bb_squeeze = False
            if len(closes) >= 24:
                widths = [compute_bb_width_pct(closes[:-(3-i)] if i < 3 else closes, 20, 2.0) for i in range(4)]
                bb_squeeze = all(w is not None and w < 0.050 for w in widths)  # 5% threshold per BTC research
            if bb_width:
                import logging as _log
                _log.getLogger("AMSS.Indicators").info(f"BB width={bb_width:.4f} ({bb_width*100:.3f}%) squeeze={bb_squeeze} threshold=5.000%")
            
            # BB expansion (current vs previous candle)
            bb_expansion = False
            if bb_width and len(closes) >= 21:
                prev_bb_width = compute_bb_width_pct(closes[:-1], 20, 2.0)
                if prev_bb_width and prev_bb_width > 0:
                    bb_expansion = (bb_width - prev_bb_width) / prev_bb_width > 0.50
            
            # Volume declining (last candle < 0.7x average)
            vol_declining = vol_ratio is not None and vol_ratio < 0.7
            
            # Velocity slowing (last 3 candles decreasing)
            vel_slowing = False
            if len(closes) >= 5:
                vel1 = abs(closes[-2] - closes[-3]) / closes[-3]
                vel2 = abs(closes[-3] - closes[-4]) / closes[-4]
                vel_slowing = vel1 < vel2
            
            return {
                "price": price,
                "ema8": ema8,
                "ema21": ema21,
                "ema55": ema55,
                "ema8_prev": ema8_prev,
                "ema21_prev": ema21_prev,
                "ema_cross_up": ema_cross_up,
                "ema_cross_down": ema_cross_down,
                "ema_spread_pct": ema_spread_pct,
                "atr": atr,
                "rsi": rsi,
                "adx": adx,
                "adx_vel": adx_vel,
                "bb_upper": bb_upper,
                "bb_mid": bb_mid,
                "bb_lower": bb_lower,
                "bb_width": bb_width,
                "bb_squeeze": bb_squeeze,
                "bb_expansion": bb_expansion,
                "vwap": vwap,
                "vwap_dist": vwap_dist,
                "vol_pct": vol_pct,
                "vol_ratio": vol_ratio,
                "velocity": velocity,
                "velocity_signed": velocity_signed,
                "vol_declining": vol_declining,
                "vel_slowing": vel_slowing,
            }
        except Exception as e:
            logger.error(f"Indicator computation error: {e}", exc_info=True)
            return None
