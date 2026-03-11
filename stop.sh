#!/bin/bash
# AMSS v5.0 - Stop Bot

SESSION="amss_v5"

if screen -list | grep -q "$SESSION"; then
    screen -S "$SESSION" -X quit
    echo "✅ AMSS v5.0 stopped."
else
    echo "ℹ️  Bot is not running."
fi
