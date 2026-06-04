import sys, os
_here = os.path.dirname(os.path.abspath(__file__))
_project = os.path.dirname(_here)
_repo = os.path.dirname(_project)
sys.path.insert(0, _repo)
from forex_copilot.journal.trade_journal import TradeJournal
from sqlalchemy import text

j = TradeJournal(db_path="data/trade_journal.db")
with j.engine.connect() as c:
    cols = [r[1] for r in c.execute(text("PRAGMA table_info(suggestions)")).fetchall()]
    snap = c.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='equity_snapshots'")).fetchone()

print("detector_name in suggestions:", "detector_name" in cols)
print("equity_snapshots table exists:", snap is not None)
print("All suggestion columns:", cols)
