"""No UI inference logic: delegate to the shared service tools and LangGraph."""
from pathlib import Path
from importlib.metadata import version
from urllib.parse import urlsplit
import json,hashlib,math
from uuid import uuid4
from chainshield.agents import WorkflowTools,ChainShieldWorkflow
from chainshield.knowledge.generation import finite_copy
from chainshield.services.types import ServiceFault
PAGES=("Overview","Shipment risk","Incident analysis","Knowledge search","Scenario planning","Combined workflow")
MODEL_NAMES={"dataco_risk":"DataCo / late-delivery risk","india_nepal_relevance":"India-Nepal / disaster relevance","india_nepal_type":"India-Nepal / flood-earthquake type","india_nepal_humanitarian":"India-Nepal / humanitarian information","crisismmd_screening":"CrisisMMD / informative screening","crisismmd_humanitarian":"CrisisMMD / humanitarian category"}

def local_review_allowed(argv,address):
    return '--local-review' in argv and address in {'127.0.0.1','localhost','::1'}

def safe_source_url(value):
    if not isinstance(value,str) or any(ord(c)<33 for c in value):return None
    try:
        parsed=urlsplit(value)
        if parsed.scheme in {'http','https'} and parsed.hostname and not parsed.username and not parsed.password:return value
    except ValueError:pass
    return None

def probability_rows(value):
    raw=value.get('raw_probabilities',{});cal=value.get('calibrated_probabilities',{})
    rows=[]
    for kind,data in [('Raw model',raw),('Calibrated',cal)]:
        if not isinstance(data,dict):raise ServiceFault('DASHBOARD_PROBABILITY','Invalid probability mapping')
        for label,p in data.items():
            if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:raise ServiceFault('DASHBOARD_PROBABILITY','Invalid finite probability')
            rows.append({'Class':str(label),'Representation':kind,'Probability':p})
    return rows

def scenario_request(*,budget,actions,contacts,operations,order_id,original_date,original_outcome,scenario_date,exposure):
    value={'hypothetical':True,'budget_inr':budget,'requested_actions':actions,'available_contacts':contacts,'approvals':['operations'] if operations else [],'original':{'order_id':order_id},'overrides':{},'exposure':{'status':exposure}}
    if original_date:value['original']['order_date']=original_date
    if original_outcome!='Unknown':value['original']['recorded_outcome']=int(original_outcome)
    if scenario_date:value['overrides']['scenario_order_date']=scenario_date
    return finite_copy(value)

class DashboardRuntime:
    """Cache only this key-free model/service resource; never cache user results."""
    def __init__(self,root):
        self.root=Path(root).resolve();self.policy=json.loads((self.root/'configs/deployment/dashboard.v1.json').read_text(encoding='utf-8'))
        expected={'schema_version':1,'stage':'local_review','generation_enabled':False,'public_access_enabled':False,'authentication_implemented':False,'streamlit_version':'1.67.0','plotly_version':'6.9.0'}
        if set(self.policy)!=set(expected)|{'final_summary_sha256'} or any(self.policy[k]!=v or type(self.policy[k]) is not type(v) for k,v in expected.items()):raise ServiceFault('DASHBOARD_CONFIG','Unexpected dashboard policy')
        for name in ('streamlit','plotly'):
            if version(name)!=self.policy[name+'_version']:raise ServiceFault('DASHBOARD_DEPENDENCY','Dashboard package version differs from reviewed configuration')
        self.tools=WorkflowTools(self.root);self.workflow=ChainShieldWorkflow(self.root,tools=self.tools)
    def overview(self):
        raw=(self.root/'artifacts/research-v2/closeout/final-test-summary.json').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=self.policy['final_summary_sha256']:raise ServiceFault('DASHBOARD_EVIDENCE','Saved final-test evidence changed')
        summary=json.loads(raw);registry=json.loads((self.root/'configs/research-v2/deployment-registry.json').read_text())
        freeze=(self.root/registry['freeze_path']).read_bytes()
        if hashlib.sha256(freeze).hexdigest()!=registry['freeze_sha256'] or summary['freeze_sha256']!=registry['freeze_sha256']:raise ServiceFault('DASHBOARD_EVIDENCE','Freeze binding changed')
        metrics=[{'Dataset / task':MODEL_NAMES.get(x['model_id'],x['model_id']),'Final macro-F1':x['macro_f1'],'Final accuracy':x['accuracy'],'Records':x['records'],'Calibration':x['calibration_method']} for x in summary['results']]
        return {'metrics':metrics,'freeze_sha256':registry['freeze_sha256'],'summary_sha256':self.policy['final_summary_sha256'],'review_policy':registry['review_policy']}
    def shipment(self,record,domain_eligible=False):
        return finite_copy(self.tools.shipment({'record':record,'domain_eligible':domain_eligible},str(uuid4())).to_dict())
    def incident(self,*,dataset,text,domain_eligible=False,type_eligible=False,disaster_type_hint=None):
        return finite_copy(self.tools.incident({'dataset':dataset,'text':text,'domain_eligible':domain_eligible,'type_eligible':type_eligible,'disaster_type_hint':disaster_type_hint},str(uuid4())).to_dict())
    def knowledge(self,question,scope):return finite_copy(self.tools.knowledge(question,scope,str(uuid4())).to_dict())
    def scenario(self,value):return finite_copy(self.tools.scenario(value,str(uuid4())).to_dict())
    def combined(self,value):
        # This UI batch never accepts a provider key or enables generation.
        value=finite_copy(value)
        if value.get('generate',False) is not False:raise ServiceFault('DASHBOARD_GENERATION_DISABLED','Generation is disabled in this UI batch')
        value['generate']=False
        return finite_copy(self.workflow.invoke(value).to_dict())
