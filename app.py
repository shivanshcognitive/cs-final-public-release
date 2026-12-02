"""ChainShield Streamlit entry point. Start explicitly in local-review mode."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src"))
from chainshield.dashboard.app import main
if __name__=="__main__":main(ROOT)
