"""ChainShield Version 3 operations command centre; previous entry points are preserved."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.v3.app import main
if __name__=='__main__':main(ROOT)
