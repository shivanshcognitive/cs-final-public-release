# Verify the independent release before authenticated application startup.
from pathlib import Path
import sys,json,hashlib
import streamlit as st
ROOT=Path(__file__).resolve().parent
EXPECTED_MANIFEST='0846e6e80c0cd3caa23746f8dd8747fe4c75e3215085d351984a93423964f3f0'
@st.cache_resource(show_spinner=False)
def verified(signatures):
 from importlib.util import spec_from_file_location,module_from_spec
 spec=spec_from_file_location('reviewer_integrity',ROOT/'scripts/value_release/build_release.py');module=module_from_spec(spec);spec.loader.exec_module(module)
 return module.verify(ROOT)
try:
 raw=(ROOT/'runtime-manifest.json').read_bytes()
 if hashlib.sha256(raw).hexdigest()!=EXPECTED_MANIFEST:raise ValueError('Manifest mismatch')
 manifest=json.loads(raw);signatures=[]
 for relative in manifest['files']:
  value=(ROOT/relative).stat();signatures.append((relative,value.st_size,value.st_mtime_ns,value.st_ctime_ns))
 verified(tuple(signatures))
except Exception:
 st.error('RELEASE_INTEGRITY: A packaged file changed or is missing. No replacement model, index or dataset is downloaded.');st.stop()
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.value_release.app import main
main(ROOT)
