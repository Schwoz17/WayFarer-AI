import os
import sys
from pathlib import Path

# Tests never write to the real eval log and never load ML models.
os.environ.setdefault("LOG_EVENTS", "0")
os.environ.setdefault("DEMO_MODE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
