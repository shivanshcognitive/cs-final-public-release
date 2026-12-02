"""One shared, source-bound shipment estimator for the value dashboard and agent."""
from pathlib import Path
from uuid import uuid4
import json,gzip,hashlib,threading,math
import numpy as np
import joblib
from xgboost import DMatrix
from chainshield.ml.features import feature_frame
from chainshield.services.types import Prediction,ServiceResponse,ServiceFault,failed
from chainshield.dashboard.controller import DashboardRuntime
from chainshield.knowledge.generation import finite_copy

class ValueRuntime:
 def __init__(self,root):
  self.root=Path(root).resolve();self.base=DashboardRuntime(root);self._loaded=None;self._lock=threading.RLock()
 def __getattr__(self,name):return getattr(self.base,name)
 def assets(self):
  with self._lock:
   if self._loaded is not None:return self._loaded
   folder=self.root/'artifacts/value-release/shipment-runtime-v1';registry=json.loads((folder/'registry.json').read_text())
   for name in ['model.joblib','features.json.gz']:
    with (folder/name).open('rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
    if actual!=registry['files'][name]:raise ServiceFault('MODEL_INTEGRITY','Value-release shipment asset changed')
   maximum=registry['expanded_feature_bytes']
   if type(maximum) is not int or not 0<maximum<100_000_000:raise ServiceFault('MODEL_INTEGRITY','Invalid feature asset size')
   with gzip.open(folder/'features.json.gz','rb') as f:raw=f.read(maximum+1)
   if len(raw)!=maximum:raise ServiceFault('MODEL_INTEGRITY','Feature asset expansion differs')
   records=json.loads(raw);bundle=joblib.load(folder/'model.joblib')
   if len(records)!=registry['records'] or bundle['calibrator'] is not None:raise ServiceFault('MODEL_INTEGRITY','Unexpected runtime feature or calibration contract')
   self._loaded=registry,records,bundle['model'];return self._loaded
 def shipment(self,record,domain_eligible=False):
  request=str(uuid4())
  try:
   if not isinstance(record,dict):raise ServiceFault('INPUT_RECORD','Supply an order record')
   registry,records,model=self.assets();identifier=str(record.get('order_id',''))
   if identifier not in records or identifier.startswith('USER-'):
    response=self.base.shipment(record,domain_eligible=domain_eligible)
    if response.get('result'):
     response['result']['warnings'].append('Shipping-profile fallback: complete source-bound features are unavailable for this input.')
     response['result']['details']['estimator_route']='frozen_shipping_profile_fallback'
    return response
   features=records[identifier]
   if record.get('shipping_mode')!=features['shipping_mode'] or float(record.get('scheduled_shipping_days',-1))!=features['scheduled_shipping_days']:raise ServiceFault('INPUT_SOURCE_MISMATCH','Order fields differ from the pinned historical record; use a new operator-supplied order ID for a scenario')
   frame=feature_frame([features],registry['feature_spec']);raw=np.asarray(model.predict_proba(frame)[0],dtype=float)
   if not np.isfinite(raw).all() or (raw<0).any() or not np.isclose(raw.sum(),1,atol=1e-6):raise ServiceFault('PREDICTION_INVALID','Invalid model probabilities')
   raw=raw/raw.sum();positive=float(raw[1]);label=int(raw.argmax());confidence=float(raw[label]);reasons=[]
   if domain_eligible is not True:reasons.append('DOMAIN_UNCONFIRMED')
   if confidence<registry['review_confidence']:reasons.append('LOW_CONFIDENCE')
   transformed=model.named_steps['features'].transform(frame);names=model.named_steps['features'].get_feature_names_out();booster=model.named_steps['classifier'].get_booster();contrib=booster.predict(DMatrix(transformed),pred_contribs=True)[0]
   logit=float(contrib.sum());reconstructed=1/(1+math.exp(-logit))
   if abs(reconstructed-positive)>1e-5:raise ServiceFault('EXPLANATION_INVALID','Contribution reconstruction differs from the model')
   terms=[{'feature':str(name),'contribution':float(value)} for name,value in zip(names,contrib[:-1])];terms=sorted(terms,key=lambda x:abs(x['contribution']),reverse=True)
   explanation={'available':True,'method':'XGBoost TreeSHAP','explained_class':1,'unit':'log_odds','intercept':float(contrib[-1]),'linear_score':logit,'terms':terms[:12],'unshown_contribution':float(sum(x['contribution'] for x in terms[12:])),'interpretation':'Additive fitted-model attribution; not a causal effect or verified incident exposure.'}
   result=Prediction(model_id=registry['model_id'],dataset='dataco',task='shipment_late_risk',status='review_required' if reasons else 'predicted',label=None if reasons else label,raw_label=label,confidence=confidence,classes=(0,1),raw_probabilities={'0':float(raw[0]),'1':positive},calibrated_probabilities={'0':float(raw[0]),'1':positive},calibration_method='identity',reason_codes=tuple(reasons),warnings=('Historical temporal-backtest estimator; no claim of independently verified shipment exposure.',),model_version=registry['model_version'],provenance={'model_sha256':registry['files']['model.joblib'],'source_sha256':registry['source_sha256'],'comparison_sha256':registry['comparison_sha256'],'training_scope':registry['training_scope']},explanation=explanation,details={'order_id':identifier,'late_risk_probability':positive,'model_inputs':features,'prediction_cutoff':'order_creation','shipment_exposure':'unknown','estimator_route':'full_feature_source_bound','meaning':'Historical delay probability; does not estimate disaster causality, intervention benefit or savings.'}).to_dict()
   return finite_copy(ServiceResponse('shipment_risk',request,'review_required' if reasons else 'ok',result).to_dict())
  except ServiceFault as error:return finite_copy(failed('shipment_risk',request,error).to_dict())
  except Exception:return finite_copy(failed('shipment_risk',request,ServiceFault('PREDICTION_FAILED','Full-feature shipment estimation did not complete; no substitute score was returned')).to_dict())