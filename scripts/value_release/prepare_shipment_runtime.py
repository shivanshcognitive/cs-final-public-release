"""Prepare versioned full-feature inference assets; no extra fitting or source mutation."""
from pathlib import Path
import sys,csv,json,gzip,hashlib,shutil
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from chainshield.ml.train import sha256,verify_processed
source=ROOT/'artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace/data/processed/research-v2/paired_v2/control/dataco'
comparison=ROOT/'artifacts/value-release/shipment-comparison-v1'
out=ROOT/'artifacts/value-release/shipment-runtime-v1'
if out.exists():raise FileExistsError(out)
verify_processed(source)
results=json.loads((comparison/'results.json').read_text());m=results['models']['full_xgb_100_3'];completion=json.loads((comparison/'completion.json').read_text())
model=comparison/'full_xgb_100_3.joblib'
if sha256(model)!=completion['files'][model.name]:raise ValueError('Comparison model integrity differs')
if m['calibration']!='identity':raise ValueError('Review changed mapping before publishing')
spec=m['feature_spec'];fields=spec['numeric_features']+spec['categorical_features'];records={}
with (source/'canonical.csv').open(encoding='utf-8',newline='') as f:
 for r in csv.DictReader(f):
  if r['eligible']=='1':records[r['order_id']]={k:float(r[k]) if k in spec['numeric_features'] else r[k] for k in fields}
out.mkdir();shutil.copyfile(model,out/'model.joblib')
raw=json.dumps(records,separators=(',',':'),allow_nan=False).encode()
with (out/'features.json.gz').open('wb') as f:
 with gzip.GzipFile(fileobj=f,mode='wb',mtime=0) as compressed:compressed.write(raw)
registry={'model_id':'dataco_full_risk_value_v1','model_version':'value-release/temporal-xgb-v1','feature_spec':spec,'records':len(records),'review_confidence':.8,'calibration':'identity','files':{name:sha256(out/name) for name in ['model.joblib','features.json.gz']},'expanded_feature_bytes':len(raw),'source_sha256':sha256(source/'canonical.csv'),'comparison_sha256':sha256(comparison/'results.json'),'training_scope':'First 60% of original training dates; probability calibration chosen on next 20%; temporal assessment on final 20%. No refit after assessment.','decision':'Use richer candidate for pinned historical records; preserve frozen shipping-profile fallback for incomplete operator inputs.','evidence':'Improved temporal log-loss and Brier score; essentially unchanged macro-F1. Historical-data backtest, not fresh independent final-test evidence.','original_freeze_modified':False,'outcome_fields_in_features':False,'exposure':'unknown'}
(out/'registry.json').write_text(json.dumps(registry,indent=2)+'\n')
print('Prepared '+str(len(records))+' feature records and versioned inference model.')