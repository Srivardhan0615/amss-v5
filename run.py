#!/usr/bin/env python3
"""
AMSS v5.0 - Adaptive Market Strategy System
Delta Exchange India · BTCUSD Perpetual · 2026
Version 5.0 - Battle-Tested Edition
"""

import os
import sys

def main():
    os.makedirs("logs", exist_ok=True)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    
    from src.main_bot import AMSSBot
    bot = AMSSBot()
    bot.run()

if __name__ == "__main__":
    main()
