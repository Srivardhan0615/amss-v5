#!/bin/bash
# AMSS v5.0 - VM Startup Script
# Run this once after VM setup

echo "=========================================="
echo "  AMSS v5.0 - Setup Script"
echo "=========================================="

# Update system
sudo apt-get update -y
sudo apt-get install -y python3-pip python3-venv screen git

# Create virtual environment
cd /home/$USER/amss_v5
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Copy .env template
if [ ! -f .env ]; then
    cp .env.template .env
    echo ""
    echo "⚠️  IMPORTANT: Edit .env file with your credentials:"
    echo "   nano .env"
    echo ""
fi

# Create logs directory
mkdir -p logs

echo ""
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "1. Edit .env:          nano .env"
echo "2. Set Phase in config: nano config/config.py  (set PHASE=1 for log-only)"
echo "3. Start the bot:      ./start.sh"
echo ""
