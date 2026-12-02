"""Versioned CPU-only comparison; no network and no final-test scoring."""
from pathlib import Path
import sys,json,csv,copy,hashlib,time,warnings
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
import numpy as np
import joblib
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss,brier_score_loss,f1_score,roc_auc_score
from sklearn.exceptions import ConvergenceWarning
from threadpoolctl import threadpool_limits
from chainshield.ml.train import build_risk_models,sha256,verify_processed
from chainshield.ml.features import feature_frame
OUT=ROOT/'artifacts/value-release/shipment-comparison-v1'

def metrics(y,p):
 return {'records':len(y),'log_loss':float(log_loss(y,np.column_stack([1-p,p]),labels=[0,1])),'brier_score':float(brier_score_loss(y,p)),'macro_f1':float(f1_score(y,p>=.5,average='macro')),'roc_auc':float(roc_auc_score(y,p))}
def logits(p):
 p=np.clip(p,1e-7,1-1e-7);return np.log(p/(1-p)).reshape(-1,1)
def write(name,value):
 path=OUT/name
 with path.open('x',encoding='utf-8') as f:json.dump(value,f,indent=2,allow_nan=False);f.write('\n')
def main():
 if OUT.exists():raise FileExistsError('Comparison already exists; do not overwrite evidence')
 protocol=ROOT/'configs/value-release/protocol.json'
 source=ROOT/'artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace/data/processed/research-v2/paired_v2/control/dataco'
 verify_processed(source)
 with (source/'canonical.csv').open(encoding='utf-8',newline='') as f:rows=[r for r in csv.DictReader(f) if r['split']=='train' and r['eligible']=='1']
 dates=sorted({r['order_date'][:10] for r in rows});a=int(.6*len(dates));b=int(.8*len(dates));date_sets=[set(dates[:a]),set(dates[a:b]),set(dates[b:])]
 cohorts=[[r for r in rows if r['order_date'][:10] in d] for d in date_sets]
 if any(not cohort or {r['label'] for r in cohort}!={'0','1'} for cohort in cohorts):raise ValueError('Insufficient chronological class support')
 OUT.mkdir(parents=True)
 write('binding.json',{'protocol_sha256':sha256(protocol),'runner_sha256':sha256(Path(__file__)),'source_sha256':sha256(source/'canonical.csv'),'partitions':{name:{'records':len(rs),'first_date':min(r['order_date'] for r in rs),'last_date':max(r['order_date'] for r in rs),'ids_sha256':hashlib.sha256(json.dumps([r['order_id'] for r in rs]).encode()).hexdigest()} for name,rs in zip(['fit','calibration','assessment'],cohorts)},'final_test_used':False,'assessment_limitation':'Subset of historical training data previously used in earlier research; this is a versioned temporal backtest, not untouched independent evidence.'})
 config=json.loads((ROOT/'configs/training.json').read_text());results={};predictions={};y=[np.array([int(r['label']) for r in rs]) for rs in cohorts]
 specs=[('majority','majority',False),('shipping_mode','shipping_mode',False),('shipping_only_lr_0.1','logistic_regression',True),('full_xgb_100_3','xgboost',False)]
 for name,kind,shipping in specs:
  print('FIT '+name,flush=True);cfg=copy.deepcopy(config)
  if shipping:cfg['ml']['numeric_features']=['scheduled_shipping_days'];cfg['ml']['categorical_features']=['shipping_mode'];cfg['ml']['logistic']['C']=.1
  if kind=='xgboost':cfg['ml']['xgboost'].update(n_estimators=100,max_depth=3)
  model=build_risk_models(cfg)[kind];x=[feature_frame(rs,cfg['ml']) for rs in cohorts];started=time.perf_counter()
  with threadpool_limits(limits=2),warnings.catch_warnings(record=True) as captured:
   warnings.simplefilter('always',ConvergenceWarning);model.fit(x[0],y[0])
  if any(issubclass(w.category,ConvergenceWarning) for w in captured):raise ValueError('Nonconverged '+name)
  cal=model.predict_proba(x[1])[:,1];raw=model.predict_proba(x[2])[:,1]
  # Calibration choice uses only calibration dates; no assessment outcomes.
  cd=sorted({r['order_date'][:10] for r in cohorts[1]});early=set(cd[:len(cd)//2]);mask=np.array([r['order_date'][:10] in early for r in cohorts[1]])
  calibrator=None;choice='identity';choice_details={'method':'chronological calibration-only holdout'}
  if kind!='majority' and len(set(y[1][mask]))==2 and len(set(y[1][~mask]))==2:
   candidate=LogisticRegression(C=1e6,max_iter=1000).fit(logits(cal[mask]),y[1][mask]);mapped=candidate.predict_proba(logits(cal[~mask]))[:,1]
   raw_loss=metrics(y[1][~mask],cal[~mask])['log_loss'];mapped_loss=metrics(y[1][~mask],mapped)['log_loss'];choice_details.update(raw_log_loss=raw_loss,sigmoid_log_loss=mapped_loss)
   if mapped_loss<raw_loss-.001:calibrator=LogisticRegression(C=1e6,max_iter=1000).fit(logits(cal),y[1]);choice='sigmoid'
  p=calibrator.predict_proba(logits(raw))[:,1] if calibrator else raw
  scores=metrics(y[2],p);scores.update(calibration=choice,calibration_selection=choice_details,fit_seconds=time.perf_counter()-started,raw_metrics=metrics(y[2],raw),feature_spec=cfg['ml'])
  joblib.dump({'model':model,'calibrator':calibrator,'feature_spec':cfg['ml']},OUT/(name+'.joblib'),compress=3)
  restored=joblib.load(OUT/(name+'.joblib'));check=restored['model'].predict_proba(x[2])[:,1]
  if restored['calibrator'] is not None:check=restored['calibrator'].predict_proba(logits(check))[:,1]
  if not np.allclose(p,check,rtol=1e-10,atol=1e-12):raise ValueError('Reload differs')
  scores['saved_reload_verified']=True;results[name]=scores;predictions[name]=p
  print(name+' '+json.dumps({k:scores[k] for k in ['log_loss','brier_score','macro_f1','calibration']}),flush=True)
 with (OUT/'assessment-predictions.csv').open('x',encoding='utf-8',newline='') as f:
  writer=csv.writer(f);writer.writerow(['order_id','date','shipping_mode','actual_label']+list(predictions))
  for i,r in enumerate(cohorts[2]):writer.writerow([r['order_id'],r['order_date'][:10],r['shipping_mode'],int(y[2][i])]+[float(p[i]) for p in predictions.values()])
 # Paired whole-date bootstrap; dependent orders on one day stay together.
 base=predictions['shipping_only_lr_0.1'];full=predictions['full_xgb_100_3'];assess_dates=sorted(date_sets[2]);rng=np.random.default_rng(42)
 def losses(p):
  p=np.clip(p,1e-7,1-1e-7);return -(y[2]*np.log(p)+(1-y[2])*np.log(1-p))
 delta=losses(full)-losses(base);groups=[np.array([i for i,r in enumerate(cohorts[2]) if r['order_date'][:10]==d]) for d in assess_dates]
 samples=[float(delta[np.concatenate([groups[i] for i in rng.integers(0,len(groups),len(groups))])].mean()) for _ in range(500)]
 interval=np.quantile(samples,[.025,.975]).tolist()
 comparison={'full_minus_shipping_log_loss':float(delta.mean()),'paired_date_bootstrap_95_percent_interval':interval,'bootstrap_repetitions':500,'macro_f1_delta':results['full_xgb_100_3']['macro_f1']-results['shipping_only_lr_0.1']['macro_f1'],'decision':'review_required_no_runtime_promotion','reason':'Compare uncertainty, calibration and feature availability; score variety alone is not predictive value.'}
 write('results.json',{'models':results,'comparison':comparison,'final_test_used':False})
 write('completion.json',{'files':{p.name:sha256(p) for p in OUT.iterdir() if p.is_file()},'status':'comparison_complete_not_promoted'})
 print(json.dumps(comparison),flush=True)
if __name__=='__main__':main()