"""Verify the dashboard controller with actual saved assets; no live provider or server."""
from pathlib import Path
import sys,json,socket,time,hashlib,html
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.controller import DashboardRuntime

def main():
    def blocked(*a,**k):raise RuntimeError('Dashboard verification prohibits network')
    socket.socket.connect=blocked;socket.socket.connect_ex=blocked
    out=ROOT/'artifacts/dashboard/ui-v1/real-services'
    if (out/'results.json').exists():raise RuntimeError('Preserve existing verification')
    runtime=DashboardRuntime(ROOT);rows={};start=time.perf_counter()
    rows['overview']=runtime.overview()
    rows['shipment']=runtime.shipment({'order_id':'synthetic-dashboard-1','shipping_mode':'First Class','scheduled_shipping_days':1},True)
    rows['india_nepal']=runtime.incident(dataset='india_nepal',text='Flood rescue volunteers need water and food.',domain_eligible=True,type_eligible=True,disaster_type_hint='flood')
    rows['crisismmd']=runtime.incident(dataset='crisismmd',text='Earthquake survivors need shelter and medical assistance.',domain_eligible=True)
    rows['knowledge']=runtime.knowledge('What carrier checks support road transport planning?','operational_guidance')
    scenario={'hypothetical':True,'budget_inr':'500','available_contacts':['carrier'],'approvals':['operations'],'requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'original':{'order_date':'2016-01-01','recorded_outcome':1},'overrides':{'scenario_order_date':'2020-01-01'},'exposure':{'status':'unknown'}}
    rows['scenario']=runtime.scenario(scenario)
    rows['combined']=runtime.combined({'question':'What should a humanitarian logistics assessment investigate before a response is planned?','shipment':{'record':{'order_id':'synthetic-dashboard-2','shipping_mode':'First Class','scheduled_shipping_days':1},'domain_eligible':True},'incidents':[{'dataset':'india_nepal','text':'Flood rescue volunteers need water.','domain_eligible':True,'type_eligible':True,'disaster_type_hint':'flood'},{'dataset':'crisismmd','text':'Earthquake survivors need shelter.','domain_eligible':True}],'scenario':scenario})
    for key,value in rows.items():
        if key!='overview' and value.get('error'):raise RuntimeError('Unexpected real-service error: '+key)
    assert len(rows['overview']['metrics'])==6
    assert len(rows['india_nepal']['result']['tasks'])==3 and len(rows['crisismmd']['result']['tasks'])==2
    assert rows['scenario']['result']['requested_bundle']['permitted'] is False
    assert all(rows['combined']['result']['validation'].values())
    assert runtime.tools._provider is None
    summary={'real_controller_paths':7,'pages_covered':6,'model_tasks':6,'network_blocked':True,'live_calls':0,'cost_usd':0,'seconds':round(time.perf_counter()-start,3),'combined_boundary_checks':rows['combined']['result']['validation'],'over_budget_rejected':True,'generation_disabled':True,'browser_visual_review_completed':False,'public_hosting_verified':False}
    out.mkdir(parents=True,exist_ok=True);(out/'results.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');(out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(json.dumps(x,indent=2))
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Dashboard real-service verification</title><style>body{font:16px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f0f4f8;padding:15px}</style><h1>Dashboard real-service verification</h1><p>Synthetic inputs, real saved models, local evidence and constraints. No live provider, training or public server.</p><pre>'+esc(summary)+'</pre>'+''.join('<h2>'+html.escape(k)+'</h2><pre>'+esc(v)+'</pre>' for k,v in rows.items()),encoding='utf-8')
    print(json.dumps(summary))
if __name__=='__main__':main()
