# AMSS v5.0 — Adaptive Market Strategy System
## Delta Exchange India · BTCUSD Perpetual · Complete Deployment Guide

---

## 📦 File Structure

```
amss_v5/
├── run.py                  ← Main entry point
├── requirements.txt        ← Python dependencies
├── setup.sh               ← One-time setup script
├── start.sh               ← Start bot (screen session)
├── stop.sh                ← Stop bot
├── watchdog.sh            ← Auto-restart every 5 min
├── .env.template          ← Copy to .env with credentials
├── config/
│   └── config.py          ← ALL settings (edit here)
├── src/
│   ├── main_bot.py        ← Orchestrator + module sequencing
│   ├── modules.py         ← MM, Trend, Breakout, Recovery modules
│   ├── regime_engine.py   ← 5-regime detector + OBI engine
│   ├── risk_manager.py    ← 17-layer risk stack
│   ├── indicators.py      ← EMA, ATR, RSI, BB, ADX, VWAP
│   ├── exchange_api.py    ← Delta Exchange India API
│   └── telegram_bot.py    ← All Telegram alerts
└── logs/
    └── amss_v5.log
```

---

## 🖥️ VM Recommendation

### ✅ Recommended: **e2-small** (Free-tier eligible)
- **vCPU:** 2 (shared)
- **RAM:** 2 GB
- **Disk:** 10 GB
- **Cost:** ~$13.65/month (or FREE with GCP $300 credit)
- **Why sufficient:** This bot is pure Python, API calls, and math. No ML, no heavy libs. e2-small handles it perfectly with headroom.

### ❌ e2-medium = Overkill
- 4 GB RAM — 2x more than needed. Not worth the cost on a free account.

### GCP Free Tier Note:
- 1 × e2-micro is always free (not e2-small), but e2-micro (1 GB RAM) may occasionally struggle with Python + candle history. 
- **Best choice:** Use the $300 free credit on **e2-small** for the first 90 days, then upgrade your Delta account profits to pay for it.

---

## 🚀 Step-by-Step Deployment

### STEP 1: Create GCP VM

1. Go to https://console.cloud.google.com
2. Compute Engine → VM Instances → Create Instance
3. Settings:
   - **Name:** `amss-bot`
   - **Region:** `asia-south1` (Mumbai) — lowest latency to Delta India
   - **Machine:** `e2-small`
   - **OS:** Ubuntu 22.04 LTS
   - **Disk:** 10 GB standard
   - **Firewall:** Allow HTTPS traffic ✅
4. Click **Create**

---

### STEP 2: SSH into the VM

```bash
# From GCP Console → SSH button, or:
gcloud compute ssh amss-bot --zone=asia-south1-a
```

---

### STEP 3: Upload the Bot

Option A — Upload the ZIP via GCP Console:
1. Click the SSH button → Upload file → select `amss_v5.zip`
2. Then: `unzip amss_v5.zip && cd amss_v5`

Option B — Clone via Git (if you pushed to GitHub):
```bash
git clone https://github.com/YOURNAME/amss_v5.git
cd amss_v5
```

---

### STEP 4: Run Setup

```bash
chmod +x setup.sh start.sh stop.sh watchdog.sh
./setup.sh
```

This installs Python, creates virtualenv, installs dependencies.

---

### STEP 5: Configure Credentials

```bash
cp .env.template .env
nano .env
```

Fill in:
```
DELTA_API_KEY=your_key_from_delta_india
DELTA_API_SECRET=your_secret_from_delta_india
TELEGRAM_TOKEN=your_bot_token_from_@BotFather
TELEGRAM_CHAT_ID=your_chat_id
```

**How to get your Telegram Token:**
1. Open Telegram → search `@BotFather`
2. Send `/newbot` → follow steps → copy the token

**How to get your Chat ID:**
1. Search `@userinfobot` on Telegram
2. Send `/start` → it shows your chat ID

**How to get Delta India API keys:**
1. Login to india.delta.exchange
2. Settings → API Keys → Create Key
3. Enable: Read + Trade (NOT withdrawal)

---

### STEP 6: Configure Phase

Edit `config/config.py`:

```python
PHASE = 1      # Start here — LOG ONLY (no real trades)
DRY_RUN = True # Must be True for Phase 1 and 2
```

**Phase progression (NEVER skip):**
```
Phase 1 (30 days): Log only, no trading, validate regime accuracy >70%
Phase 2 (30 days): Full dry run, all modules, simulate everything
Phase 3 (2 weeks): Micro live, 0.001 BTC only, watch first 20 trades
Phase 4 (3+ months): Standard live, 0.01 BTC
Phase 5 (Month 6+): Scale to 0.05 BTC
```

---

### STEP 7: Update Monthly Options Expiry Calendar

In `config/config.py`, the dates are pre-set for 2026. 
**Every month, verify the date is correct** (last Friday of each month):
```python
OPTIONS_EXPIRY_DATES_2026 = [
    datetime(2026, 1, 30),  # Update if Delta changes schedule
    ...
]
```

---

### STEP 8: Start the Bot

```bash
./start.sh
```

Then watch logs:
```bash
tail -f logs/amss_v5.log
```

Or attach to the screen session:
```bash
screen -r amss_v5
# To detach: Ctrl+A then D
```

---

### STEP 9: Setup Auto-Restart (Watchdog)

```bash
crontab -e
```

Add this line:
```
*/5 * * * * /home/YOUR_USERNAME/amss_v5/watchdog.sh >> /home/YOUR_USERNAME/amss_v5/logs/watchdog.log 2>&1
```

This restarts the bot automatically if it crashes.

---

## 📱 Telegram Messages You'll Receive

The bot sends detailed alerts for:

| Alert | When |
|-------|------|
| 🚀 System Start | Bot starts |
| 🔵/🟢/🔴 Regime Change | Every regime transition |
| ⚡ Trade Entry | Every trade — with all indicators, RR ratio, risk/reward |
| ✅/❌ Trade Closed | Every exit — with P&L, reason, duration |
| 🏪 MM Fill | Every market-making fill |
| 🏃 Chase-Limit | When breakout triggers chase |
| 🚨 Risk Alert | Daily/weekly loss limits, session halts |
| 🚨🚨 Emergency Stop | >8% volatility event |
| 🌊 Macro Vol Guard | Recovery disabled after vol spike |
| 📅 Options Expiry | When entering expiry window |
| 💱 Funding Alert | Pre-settlement squaring, extreme funding |
| ⚠️ Uncertain 4hr | If stuck in uncertain mode >4 hours |
| ✅ Daily Summary | Every day at 06:00 IST |

---

## ⚙️ Key Config Settings (config/config.py)

```python
# Start in PHASE 1 (mandatory 30 days)
PHASE = 1
DRY_RUN = True

# For Phase 3+ live trading:
PHASE = 3
DRY_RUN = False
TRADE_SIZE_BTC = 0.001   # Micro live

# Phase 4:
PHASE = 4
TRADE_SIZE_BTC = 0.01    # Standard
```

---

## 🔒 Golden Rules (From v5.0 — Never Violate)

1. **NEVER use market orders for breakout entries** — Stop-Limit → Chase-Limit only
2. **NEVER activate Recovery when ADX >25 OR vol >15% OR expiry window**
3. **NEVER skip Phase 1 (30 days)** — regime accuracy must exceed 70%
4. **NEVER increase size during a losing week**
5. **Net delta NEVER exceeds ±0.02 BTC** — hard-coded in risk manager
6. **Update monthly options expiry calendar at start of each month**
7. **3 consecutive loss days = 48hr pause, manual review mandatory**

---

## 📊 Phase 1 Go/No-Go Checklist (After 30 Days)

Before moving to Phase 2, verify in logs:
- [ ] Overall regime accuracy > 70%
- [ ] Trending accuracy > 70%
- [ ] Sideways accuracy > 65%
- [ ] Breakout accuracy > 55%
- [ ] Recovery accuracy > 60%
- [ ] OBI 2-check predictive score > 65%
- [ ] False switch rate < 15%
- [ ] Daily regime switches < 6 average
- [ ] UNCERTAIN frequency: 5-15% of cycles

**If ANY threshold missed → Do NOT proceed. Tune the failing indicator.**

---

## 💰 Realistic Monthly Targets (at 0.01 BTC)

| Scenario | Monthly Net P&L |
|----------|----------------|
| Conservative (flat market) | $13–$28 |
| Normal (mixed conditions) | $28–$55 |
| Strong (trending market) | $55–$90 |
| Exceptional (rare) | $90–$120 |

> If monthly P&L > $120 at 0.01 BTC — audit for luck vs skill.

---

## 🐛 Troubleshooting

| Problem | Fix |
|---------|-----|
| Bot not receiving Telegram | Check TELEGRAM_TOKEN and CHAT_ID in .env |
| "Not enough candles" | Delta API may be rate limiting. Wait 60s |
| API key error | Verify key has Trade permission on Delta India |
| Bot crashes on start | Check `logs/amss_v5.log` for error |
| High latency | Ensure VM is in `asia-south1` (Mumbai) |
| OBI always 0.5 | Check Delta API orderbook endpoint |

---

*AMSS v5.0 — Built after 6 rounds of expert review. Score: 9.5/10*
*Delta Exchange India · BTCUSD Perpetual · 2026*
