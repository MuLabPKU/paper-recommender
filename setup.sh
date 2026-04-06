#!/bin/bash
set -e

echo "=== Paper Recommender Setup ==="

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -q --upgrade pip
pip install -r requirements.txt

# Create .env from example if not exists
if [ ! -f .env ]; then
  cp .env.example .env
  echo ""
  echo "IMPORTANT: Edit .env and add your ANTHROPIC_API_KEY"
  echo "  nano .env"
fi

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. source .venv/bin/activate"
echo "  2. Edit .env: set ANTHROPIC_API_KEY"
echo "  3. In terminal 1: python scheduler.py    (fetches papers daily at 8am)"
echo "  4. In terminal 2: python app.py          (web UI at http://localhost:5000)"
