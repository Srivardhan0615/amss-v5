#!/bin/bash
# AMSS v5.0 - Watchdog / Auto-restart
# Add to crontab: */5 * * * * /home/user/amss_v5/watchdog.sh >> /home/user/amss_v5/logs/watchdog.log 2>&1

SESSION="amss_v5"
BOTDIR="$(dirname "$0")"
LOGFILE="$BOTDIR/logs/watchdog.log"

if ! screen -list 2>/dev/null | grep -q "$SESSION"; then
    LOCKFILE="/tmp/amss_watchdog.lock"
if [ -f "$LOCKFILE" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') - Watchdog already running, skipping"
    exit 0
fi
touch "$LOCKFILE"
trap "rm -f $LOCKFILE" EXIT
echo "$(date '+%Y-%m-%d %H:%M:%S') - Bot not running, restarting..."
    cd "$BOTDIR"
    ./start.sh
else
    echo "$(date '+%Y-%m-%d %H:%M:%S') - Bot OK"
fi
