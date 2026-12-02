"""ChainShield Version 2: enriched local-review investigation workspace."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.v2.app import main
if __name__=='__main__':main(ROOT)
