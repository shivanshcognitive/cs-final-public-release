"""Version 4: dataset replay and bounded agent missions; earlier versions preserved."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.v4.app import main
if __name__=='__main__':main(ROOT)
