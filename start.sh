#!/bin/bash
SESSION="amss_v5"
BOTDIR="$(cd "$(dirname "$0")" && pwd)"
LOGFILE="$BOTDIR/logs/amss_v5.log"
mkdir -p "$BOTDIR/logs"
cd "$BOTDIR"
if screen -list 2>/dev/null | grep -q "$SESSION"; then
    echo "❌ Already running. Use ./stop.sh first."
    exit 1
fi
if [ ! -f .env ]; then echo "❌ .env not found."; exit 1; fi
export $(grep -v '^#' .env | xargs)
source venv/bin/activate
PHASE=$(python3 -c "import sys; sys.path.insert(0,''); from config.config import PHASE; print(PHASE)" 2>/dev/null || echo "1")
DRY=$(python3 -c "import sys; sys.path.insert(0,''); from config.config import DRY_RUN; print(DRY_RUN)" 2>/dev/null || echo "True")
echo "🚀 Starting AMSS v5.0..."
echo "   Phase: $PHASE"
echo "   Mode:  $DRY"
echo "   Log:   $LOGFILE"
echo ""

# Inner restart loop - keeps bot running inside screen even if Python crashes
screen -dmS "$SESSION" bash -c "
cd $BOTDIR
source venv/bin/activate
export \$(grep -v '^#' .env | xargs)
while true; do
    echo \"\$(date '+%Y-%m-%d %H:%M:%S') - Starting bot...\" >> $LOGFILE
    python3 run.py >> $LOGFILE 2>&1
    EXIT_CODE=\$?
    if [ \$EXIT_CODE -eq 0 ]; then
        echo \"\$(date '+%Y-%m-%d %H:%M:%S') - Bot exited cleanly\" >> $LOGFILE
        break
    fi
    echo \"\$(date '+%Y-%m-%d %H:%M:%S') - Bot crashed (exit \$EXIT_CODE), restarting in 10s...\" >> $LOGFILE
    sleep 10
done
"

sleep 2
if screen -list 2>/dev/null | grep -q "$SESSION"; then
    echo "✅ Bot started successfully!"
    echo ""
    echo "Commands:"
    echo "  View logs:   tail -f $LOGFILE"
    echo "  Attach:      screen -r $SESSION"
    echo "  Detach:      Ctrl+A then D"
    echo "  Stop:        ./stop.sh"
else
    echo "❌ Failed to start."
fi
