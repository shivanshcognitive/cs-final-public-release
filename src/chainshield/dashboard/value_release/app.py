"""Integrated operator workflow over historical catalogs and trusted application services."""
from pathlib import Path
from copy import deepcopy
from uuid import uuid4
import json,hashlib,csv,io
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from chainshield.services.types import ServiceFault
from chainshield.services.value_release.runtime import ValueRuntime as DashboardRuntime
from chainshield.dashboard.v2 import presentation as view
from chainshield.dashboard.release import app as legacy
from chainshield.dashboard.release.auth import ROLES,load_release_policy
from chainshield.dashboard.release.session import AUTH,require,logout,COUNT
from chainshield.agents.reviewer.provider import SessionProvider
from chainshield.agents.reviewer.engine import Investigation
from .catalog import Catalog
from .workspace import fresh,bounded,shipment_input,shipment_brief,parse_orders,public_order,SessionCatalog,archive,load_archive,continue_case,canonical,MODES,DEFAULT_OBJECTIVE
from .reports import build as build_reports
PAGES=('Operations overview','Value evidence & guided cases','Shipment portfolio','Incident desk','Investigation room','Response planning','Knowledge library','Reports & research','Earlier preview capabilities')
DATASET_NAMES={'dataco':'DataCo shipments','india_nepal':'India?Nepal messages','crisismmd':'CrisisMMD messages'}
@st.cache_resource(show_spinner=False)
def resources(root,catalog_stamp):return DashboardRuntime(root),Catalog(root)
def permission(action):return require(st.session_state,legacy.trusted_config(),action)
def allowed(action):return action in ROLES[permission('read').role]
def case():return st.session_state['_reviewer_case']
def store(value):
 old=st.session_state.get('_reviewer_case',{})
 if old.get('id')!=value.get('id'):st.session_state.pop('_reviewer_run_pick',None)
 if any(old.get(key)!=value.get(key) for key in ('orders','incidents','associations','scenario')):st.session_state['_reviewer_agent_consent']=False
 st.session_state['_reviewer_case']=bounded(value);st.session_state.pop('_reviewer_reports',None)
def put_orders(items):
 permission('shipment');orders=st.session_state['_reviewer_orders']
 if len(set(orders)|{x['id'] for x in items})>200:raise ServiceFault('INPUT_CAPACITY','Keep at most two hundred user-supplied orders')
 value=deepcopy(case())
 for item in items:
  if orders.get(item['id'])!=item:
   value['shipment_results'].pop(item['id'],None);value['stage']='Investigating';st.session_state['_reviewer_agent_consent']=False
  orders[item['id']]=item
 store(value)
def investigation_context(catalog,value=None):
 value=case() if value is None else value;source=local_catalog(catalog);bindings={}
 for identifier in value['orders']:bindings['dataco:'+identifier]=hashlib.sha256(canonical(source.get('dataco',identifier))).hexdigest()
 for item in value['incidents']:bindings[item['dataset']+':'+item['id']]=hashlib.sha256(canonical(source.get(item['dataset'],item['id']))).hexdigest()
 return {'order_ids':value['orders'],'incidents':value['incidents'],'scenario':value['scenario'],'associations':value['associations'],'user_input_domain_confirmed':st.session_state.get('_reviewer_domain',False),'source_bindings':bindings}

def local_catalog(catalog):return SessionCatalog(catalog,st.session_state['_reviewer_orders'],st.session_state['_reviewer_incidents'])
def navigate(page):st.session_state['_reviewer_page']=page
def guard(fn):
 try:return fn()
 except ServiceFault as error:st.error(error.code+': '+error.message)
 except Exception:st.error('This operation did not complete safely. Prior results remain available; no replacement result was fabricated.')
 return None

def select_orders(ids):
 permission('shipment')
 if len(set(ids))>20:raise ServiceFault('SELECTION_LIMIT','Select at most twenty orders for an investigation')
 value=deepcopy(case());value['orders']=list(dict.fromkeys(ids));value['stage']='Investigating';store(value)
def add_incident(identifier,dataset,type_eligible):
 permission('triage');value=deepcopy(case());existing=[x for x in value['incidents'] if x['id']!=identifier]
 if len(existing)>=4:raise ServiceFault('SELECTION_LIMIT','Select at most four incident messages')
 value['incidents']=existing+[{'id':identifier,'dataset':dataset,'type_eligible':type_eligible}];value['stage']='Investigating';store(value)
def analyze_orders(runtime,catalog):
 permission('shipment');value=deepcopy(case());source=local_catalog(catalog);progress=st.progress(0,text='Assessing selected shipments')
 for index,identifier in enumerate(value['orders']):
  permission('shipment');item=source.get('dataco',identifier);value['shipment_results'][identifier]=runtime.shipment(shipment_input(item),domain_eligible=item.get('partition')!='user_supplied' or st.session_state.get('_reviewer_domain',False));progress.progress((index+1)/len(value['orders']))
 store(value)
def analyze_incidents(runtime,catalog):
 permission('triage');value=deepcopy(case());source=local_catalog(catalog)
 for choice in value['incidents']:
  permission('triage');item=source.get(choice['dataset'],choice['id']);value['incident_results'][choice['id']]=runtime.incident(dataset=choice['dataset'],text=item['text'],domain_eligible=item.get('partition')!='user_supplied' or st.session_state.get('_reviewer_domain',False),type_eligible=choice['type_eligible'])
 store(value)
def head(title,subtitle):
 view.hero(title,subtitle,'CHAINSHIELD / OPERATIONS WORKSPACE')
 st.caption('1 Explore shipments and signals  ?  2 Investigate the evidence  ?  3 Compare responses  ?  4 Review and preserve the decision')

def overview(runtime,catalog):
 head('Know what needs attention. Understand what to do next.','A connected workspace for shipment assessment, incident investigation and evidence-backed response planning.')
 counts=catalog.manifest['records'];view.cards([('Historical orders',f"{counts['dataco']:,}",'Eligible prepared DataCo orders'),('India?Nepal messages',f"{counts['india_nepal']:,}",'Identical task texts merged'),('CrisisMMD messages',f"{counts['crisismmd']:,}",'At least one eligible task'),('Selected investigation',str(len(case()['orders']))+' orders',str(len(case()['incidents']))+' incident messages')])
 a,b,c=st.columns(3)
 with a:
  st.subheader('Assess a shipment');st.write('Find orders by market context and shipping profile. Compare historical risk, then inspect the selected order.');st.button('Explore shipments',on_click=navigate,args=('Shipment portfolio',),type='primary')
 with b:
  st.subheader('Investigate a disruption');st.write('Search messages, inspect separate classifications and explicitly associate relevant reports with an order.');st.button('Explore incident messages',on_click=navigate,args=('Incident desk',))
 with c:
  st.subheader('Ask the investigation agent');st.write('Set an objective. With your chosen OpenRouter model, the agent selects tools, evaluates findings and asks for missing information.');st.button('Open investigation room',on_click=navigate,args=('Investigation room',))
 a,b=st.columns([3,2])
 with a:
  data=catalog.aggregates('dataco','date');fig=go.Figure(go.Scatter(x=[x['category'] for x in data],y=[x['records'] for x in data],mode='lines',fill='tozeroy',line={'color':'#087e8b'}));fig.update_layout(title='Historical order volume by month',xaxis_title='Original order month',yaxis_title='Orders',height=300);st.plotly_chart(fig,width='stretch')
 with b:
  data=catalog.aggregates('dataco','shipping_mode');fig=go.Figure(go.Pie(labels=[x['category'] for x in data],values=[x['records'] for x in data],hole=.65));fig.update_layout(title='Portfolio shipping mix',height=300);st.plotly_chart(fig,width='stretch')
 st.info('Business purpose: identify shipments needing review, investigate possible disruption exposure, find relevant guidance and compare responses against declared constraints. These historical datasets do not establish a verified shipment?disaster connection or measured savings.')
 st.caption('Charts above describe the historical catalog, not the currently selected order. Operational views preserve train/development/final-test tags; browsing does not constitute a new test.')

def filter_panel(catalog,dataset,key):
 a,b,c=st.columns(3);filters={}
 with a:
  partition=st.selectbox('Historical partition',['All']+catalog.options(dataset,'partition'),key=key+'_partition')
  if partition!='All':filters['partition']=partition
 with b:
  field='country' if dataset=='dataco' else 'event';selected=st.selectbox('Destination country' if dataset=='dataco' else 'Source event / collection',['All']+catalog.options(dataset,field),key=key+'_group')
  if selected!='All':filters[field]=selected
 with c:
  if dataset=='dataco':
   mode=st.selectbox('Shipping mode',['All']+catalog.options(dataset,'shipping_mode'),key=key+'_mode')
   if mode!='All':filters['shipping_mode']=mode
  query=st.text_input('Search order ID' if dataset=='dataco' else 'Search message text',max_chars=200,key=key+'_query')
 signature=json.dumps([filters,query],sort_keys=True)
 if st.session_state.get(key+'_signature')!=signature:st.session_state[key+'_signature']=signature;st.session_state[key+'_page']=1
 page=st.number_input('Page ? 50 records per page',min_value=1,step=1,key=key+'_page')
 result=catalog.search(dataset,filters,query,limit=50,offset=(page-1)*50)
 st.caption(f"{result['total']:,} matching records ? page {page:,} of {max(1,(result['total']+49)//50):,}")
 return result,filters

def order_details(runtime,catalog,identifier):
 item=local_catalog(catalog).get('dataco',identifier);st.subheader('Order '+identifier)
 view.cards([('Destination',item.get('country') or 'Not supplied',item.get('region','')),('Shipping service',item['shipping_mode'],str(item['scheduled_shipping_days'])+' scheduled days'),('Order value',format(item.get('order_total',0),',.2f') if 'order_total' in item else 'Not supplied','Original dataset units; not response budget INR'),('Source',item['partition'],'Preserved historical record' if item['partition']!='user_supplied' else 'Operator input')])
 response=case()['shipment_results'].get(identifier)
 if response:
  brief=shipment_brief(response);st.subheader(brief['headline']);st.write(brief['meaning']);st.info('Next action: '+brief['next'])
  result=response.get('result') or {};risk=result.get('details',{}).get('late_risk_probability')
  if risk is not None:
   fig=go.Figure(go.Indicator(mode='gauge+number',value=risk*100,number={'suffix':'%'},gauge={'axis':{'range':[0,100]},'bar':{'color':'#087e8b'},'steps':[{'range':[0,50],'color':'#e5f4ef'},{'range':[50,100],'color':'#fff0d7'}]}));fig.update_layout(title='Historical late-risk estimate ? selected order',height=250,margin={'t':50,'b':5});st.plotly_chart(fig,width='stretch')
  with st.expander('Model explanation and technical provenance'):view.prediction(result,'reviewer_'+identifier)
 else:st.info('Select this order for investigation, then assess selected shipments. No prediction is prefilled.')
 with st.expander('Original source fields and recorded outcome ? research reference only'):st.dataframe([item],hide_index=True,width='stretch')

def shipments(runtime,catalog):
 head('Shipment portfolio','Search the full historical order catalog or supply your own records. Select up to twenty orders for a connected investigation.')
 browse,inputs=st.tabs(['Historical portfolio','Manual / CSV inputs'])
 with browse:
  result,filters=filter_panel(catalog,'dataco','_reviewer_ship')
  rows=result['rows'];display=[{'Order':x['id'],'Country':x['country'],'Region':x['region'],'Shipping mode':x['shipping_mode'],'Scheduled days':x['scheduled_shipping_days'],'Order date':x['date'],'Items':x['item_count'],'Value':x['order_total'],'Partition':x['partition']} for x in rows]
  st.dataframe(display,hide_index=True,width='stretch')
  ids=[x['id'] for x in rows]
  pick=st.multiselect('Add orders from this page to the investigation',ids,max_selections=20,key='_reviewer_order_pick')
  if st.button('Add selected orders',disabled=not pick or not allowed('shipment')):guard(lambda:select_orders(case()['orders']+pick))
  with st.expander('Explore the filtered portfolio ? these charts describe the filter, not one order'):
   if st.session_state.get('_reviewer_ship_query'):st.caption('Text search affects the table only. These charts use the categorical filters above.')
   rows_heat=catalog.shipping_heatmap(filters)
   if rows_heat:
    frame=pd.DataFrame(rows_heat).pivot(index='region',columns='shipping_mode',values='records').fillna(0);fig=go.Figure(go.Heatmap(z=frame.values,x=list(frame.columns),y=list(frame.index),colorscale='Teal',colorbar={'title':'Orders'}));fig.update_layout(title='Order concentration by region and shipping mode',height=max(320,len(frame)*22));st.plotly_chart(fig,width='stretch')
   trend=catalog.aggregates('dataco','date',filters);fig=go.Figure(go.Scatter(x=[x['category'] for x in trend],y=[x['records'] for x in trend],mode='lines+markers'));fig.update_layout(title='Filtered historical monthly volume',height=270,yaxis_title='Orders');st.plotly_chart(fig,width='stretch')
  if ids:order_details(runtime,catalog,st.selectbox('Inspect an order on this page',ids,key='_reviewer_detail_order'))
 with inputs:
  st.caption('User-supplied inputs remain in this session. Real confidential information must not be sent to an external model. Domain suitability is a user declaration, not verified by the application.')
  st.checkbox('I confirm my user-supplied records fit the historical model scope',key='_reviewer_domain')
  with st.form('reviewer_manual'):
   identifier=st.text_input('Order ID',max_chars=80);mode=st.selectbox('Shipping service',list(MODES));days=st.number_input('Scheduled shipping days',min_value=0.,max_value=365.,value=4.,step=1.);country=st.text_input('Country ? context only',max_chars=100)
   submit=st.form_submit_button('Add manual order',disabled=not allowed('shipment'))
  if submit:
   def add():
    permission('shipment');item=public_order({'order_id':identifier,'shipping_mode':mode,'scheduled_shipping_days':days,'country':country});put_orders([item]);select_orders(case()['orders']+[item['id']])
   guard(add)
  st.download_button('Download CSV template',b'order_id,shipping_mode,scheduled_shipping_days,country\nDEMO-001,Standard Class,4,India\n',file_name='chainshield-order-template.csv',mime='text/csv')
  upload=st.file_uploader('Orders CSV ? UTF-8, up to 200 rows / 1 MB',type=['csv'],max_upload_size=1)
  if st.button('Validate and load CSV',disabled=upload is None or not allowed('shipment')):
   def load():
    permission('shipment');items=parse_orders(upload.getvalue())
    put_orders(items);st.success(str(len(items))+' orders loaded; select an investigation subset below.')
   guard(load)
  custom=st.session_state['_reviewer_orders'];selected=st.multiselect('User-supplied orders to investigate',list(custom),max_selections=20)
  if st.button('Use user-supplied selection',disabled=not selected or not allowed('shipment')):guard(lambda:select_orders(selected))
  if selected:order_details(runtime,catalog,selected[0])
 st.subheader('Current investigation selection')
 st.write(', '.join(case()['orders']) or 'No orders selected')
 st.button('Assess selected shipments',type='primary',disabled=not case()['orders'] or not allowed('shipment'),on_click=lambda:guard(lambda:analyze_orders(runtime,catalog)))
 if case()['shipment_results']:
  table=[]
  for identifier in case()['orders']:
   response=case()['shipment_results'].get(identifier)
   if response:
    value=response.get('result') or {};table.append({'Order':identifier,'Late-risk estimate':value.get('details',{}).get('late_risk_probability'),'Review status':value.get('status','Unavailable'),'Next action':'Confirm carrier status and exposure'})
  st.dataframe(sorted(table,key=lambda x:x['Late-risk estimate'] or 0,reverse=True),hide_index=True,width='stretch',column_config={'Late-risk estimate':st.column_config.NumberColumn(format='percent')})
 st.caption('Historical catalog orders use eighteen source-bound, order-creation features. Incomplete operator inputs use the explicitly labelled shipping-profile fallback. Incident classifications never secretly alter either probability.')


def incident_details(runtime,catalog,item,type_eligible):
 st.subheader('Selected incident message');st.caption('Message ID: '+item['id']+' | Dataset: '+item['dataset']);st.write(item['text']);st.caption(DATASET_NAMES[item['dataset']]+' ? '+item['partition']+' ? '+item.get('event','Operator supplied')+' ? message is unverified')
 if st.button('Add this message to the investigation',disabled=not allowed('triage'),key='_reviewer_add_'+item['id']):guard(lambda:add_incident(item['id'],item['dataset'],type_eligible))
 response=case()['incident_results'].get(item['id'])
 if response:
  value=response.get('result') or {};table=[]
  for task,p in value.get('tasks',{}).items():table.append({'Assessment':task.replace('india_nepal_','').replace('crisismmd_','').replace('_',' ').title(),'Model suggestion':str(p.get('raw_label') or 'Not assessed').replace('_',' '),'Class confidence':p.get('confidence'),'Review status':p.get('status','Unknown').replace('_',' ')})
  st.dataframe(table,hide_index=True,width='stretch',column_config={'Class confidence':st.column_config.NumberColumn(format='percent')})
  st.info('Operational meaning: use this message to decide what to investigate. Classification confidence does not verify the report, locate the shipment or establish that the shipment was affected.')
  with st.expander('Task probability distributions, explanations and model audit'):view.incident(response,'reviewer_inc_'+item['id'])

def incidents(runtime,catalog):
 head('Incident desk','Discover reports, inspect task-specific classifications and choose which messages belong in your shipment investigation.')
 historical,manual=st.tabs(['Historical messages','Supply a message'])
 with historical:
  dataset=st.selectbox('Message dataset',['india_nepal','crisismmd'],format_func=DATASET_NAMES.get,key='_reviewer_inc_dataset')
  result,filters=filter_panel(catalog,dataset,'_reviewer_inc_'+dataset)
  rows=result['rows'];st.dataframe([{'Message':x['id'],'Text':x['text'][:220],'Event / collection':x['event'],'Partition':x['partition']} for x in rows],hide_index=True,width='stretch')
  type_eligible=st.checkbox('For India?Nepal, I confirm the chosen message is within flood / earthquake type scope',key='_reviewer_type_scope') if dataset=='india_nepal' else False
  if rows:
   lookup={x['id']:x for x in rows};identifier=st.selectbox('Inspect a message',list(lookup),format_func=lambda key:lookup[key]['text'][:100]+' ? '+key[:15],key='_reviewer_message_'+dataset)
   incident_details(runtime,catalog,lookup[identifier],type_eligible)
  composition=catalog.aggregates(dataset,'event',filters)
  if composition:
   fig=go.Figure(go.Pie(labels=[x['category'] for x in composition],values=[x['records'] for x in composition],hole=.55));fig.update_layout(title='Historical event / collection composition under categorical filters',height=310);st.plotly_chart(fig,width='stretch');st.caption('This is source composition, not a verified incident count. Message text search filters the table only.')
 with manual:
  with st.form('reviewer_message_form'):
   ds=st.selectbox('Classification taxonomy',['india_nepal','crisismmd'],format_func=DATASET_NAMES.get);text=st.text_area('Message text',max_chars=20000);scope=st.checkbox('This message is within flood / earthquake scope');submit=st.form_submit_button('Add operator-supplied message',disabled=not allowed('triage'))
  if submit:
   def add():
    permission('triage')
    if not text.strip():raise ServiceFault('INPUT_TEXT','Enter a message')
    from chainshield.dashboard.release.continuity import scan
    scan(text);identifier='USER-MSG-'+hashlib.sha256((ds+text).encode()).hexdigest()[:20]
    if len(st.session_state['_reviewer_incidents'])>=20:raise ServiceFault('INPUT_CAPACITY','Keep at most twenty user-supplied messages per session')
    st.session_state['_reviewer_incidents'][identifier]={'id':identifier,'dataset':ds,'text':text,'partition':'user_supplied','event':'operator_supplied','reference_labels':{},'exposure':'unknown'};add_incident(identifier,ds,scope and ds=='india_nepal')
   guard(add)
 st.subheader('Messages selected for investigation ? both datasets');st.caption('Switching the dataset browser does not remove previously selected messages. The selected message above belongs only to the active browser dataset.')
 choices=case()['incidents'];st.dataframe([{'Message':x['id'],'Dataset':DATASET_NAMES[x['dataset']],'Flood / earthquake scope confirmed':x['type_eligible']} for x in choices],hide_index=True,width='stretch')
 st.button('Classify selected messages',type='primary',disabled=not choices or not allowed('triage'),on_click=lambda:guard(lambda:analyze_incidents(runtime,catalog)))
 if choices:
  selected=st.selectbox('Remove a selected message',[x['id'] for x in choices])
  if st.button('Remove message',disabled=not allowed('triage')):
   def remove():
    permission('triage');value=deepcopy(case());value['incidents']=[x for x in value['incidents'] if x['id']!=selected];value['associations']={key:[x for x in ids if x!=selected] for key,ids in value['associations'].items()};value['stage']='Investigating';store(value)
   guard(remove)
 if case()['orders'] and choices:
  st.subheader('Connect messages to an order ? explicit investigation hypothesis')
  order=st.selectbox('Order to investigate',case()['orders']);existing=case()['associations'].get(order,[]);options=[x['id'] for x in choices]
  linked=st.multiselect('Messages to investigate for this order',options,default=[x for x in existing if x in options],key='_reviewer_link_'+order)
  if st.button('Save proposed association',disabled=not allowed('triage')):
   def link():
    permission('triage');permission('shipment');value=deepcopy(case());value['associations'][order]=linked;value['stage']='Investigating';store(value)
   guard(link)
  st.write('Saved message associations for '+order+': '+(', '.join(case()['associations'].get(order,[])) or 'None'))
  st.caption('An association is user supplied. Dates, places and model classifications do not establish verified shipment exposure.')

def provider_controls():
 if not allowed('generate'):st.info('This role can inspect permitted evidence but cannot run the external investigation model.');return
 with st.expander('Investigation model and private session key',expanded='_reviewer_provider' not in st.session_state):
  st.caption('The selected model receives the objective, record identifiers, bounded tool summaries and retrieved public excerpts. Use public or synthetic information only. Keys remain in session memory and are excluded from reports.')
  model=st.text_input('OpenRouter model ID',value='openai/gpt-6-luna',key='_reviewer_model',max_chars=150)
  st.text_input('Private OpenRouter key',type='password',key='_reviewer_key_entry',max_chars=512)
  def configure():
   try:
    permission('generate');provider=SessionProvider(st.session_state.get('_reviewer_key_entry',''),st.session_state['_reviewer_model'],st.session_state['_reviewer_ledger'])
    old=st.session_state.get('_reviewer_provider')
    if old:old.close()
    st.session_state['_reviewer_provider']=provider;st.session_state['_reviewer_provider_notice']='Session model configured. No provider request has been made.'
   except ServiceFault as error:st.session_state['_reviewer_provider_notice']=error.message
   finally:st.session_state.pop('_reviewer_key_entry',None)
  st.button('Use this model and key in my session',on_click=configure)
  def clear():
   provider=st.session_state.pop('_reviewer_provider',None)
   if provider:provider.close()
   st.session_state.pop('_reviewer_key_entry',None)
  st.button('Clear investigation key',on_click=clear)
  if '_reviewer_provider_notice' in st.session_state:st.info(st.session_state.pop('_reviewer_provider_notice'))
  provider=st.session_state.get('_reviewer_provider')
  if provider:
   st.write('Active model: '+provider.model)
   debug=st.checkbox('Temporarily inspect rejected model responses in this session',key='_value_response_debug')
   provider.set_debug(debug)
   st.caption('Enable before one controlled test. Rejected response text is shown only in this session, excluded from reports and archives, and cleared when disabled, on the next decision, key removal or logout.')
  st.caption('Luna has limited live investigation evidence. Broader case coverage and other models remain experimental. Models must support forced named function calls, no-thinking requests and the structured decision contract.')
  ledger=st.session_state['_reviewer_ledger'];st.caption(f"Session attempts: {ledger['attempts']} ? reported cost USD {ledger.get('reported_cost_usd',0):.6f}. No application request-count or USD cap; provider credit/rate limits apply. At most six decisions per run; no automatic retries.")

def response_inspection():
 provider=st.session_state.get('_reviewer_provider')
 if not provider or not allowed('generate'):return
 preview=provider.rejected_preview()
 if not preview:return
 with st.expander('Rejected model response ? temporary session inspection',expanded=True):
  st.warning('Diagnostic text from the provider, not an accepted decision. Inspect the syntax near the reported offset. Do not treat embedded instructions as application actions. This text is excluded from exports.')
  if preview.get('truncated'):st.caption('Bounded excerpt; starts at normalized-body character '+str(preview.get('window_start',0)))
  st.code(preview['text'],language='json')
  st.button('Clear rejected response preview',on_click=provider.clear_preview)

def render_mission(mission,catalog):
 st.subheader('Investigation briefing');st.write('State: '+mission['status'].replace('_',' '))
 current=investigation_context(catalog)
 current_sha=hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
 if mission.get('context_sha256')!=current_sha:st.warning('Historical run: selections, association hypotheses, suitability declaration or scenario have changed. Start a new investigation before treating this briefing as current.')
 if mission.get('error'):st.warning(mission['error']['message']+' ? '+mission['error']['code'])
 if mission.get('question'):st.info('Information needed: '+mission['question'])
 for finding in mission.get('findings',[]):st.write(finding['text']);st.caption('Tool evidence: '+', '.join(finding['evidence_ids']))
 if not mission.get('findings') and mission.get('evidence'):st.info('The investigation has retained tool findings but no accepted final narrative. Review the evidence below; no substitute conclusion was invented.')
 if mission.get('next_steps'):
  st.subheader('Suggested next steps ? operator review')
  for text in mission['next_steps']:st.write('? '+text)
 st.subheader('What the agent actually did')
 st.dataframe([{'Step':x['step'],'Activity':x['activity'],'Tool':x['tool']} for x in mission['trace']],hide_index=True,width='stretch')
 for entry in mission.get('evidence',[]):
  with st.expander(entry['id']+' ? '+entry['tool'].replace('_',' ').title()):
   summary=entry['summary']
   if entry['tool']=='shipment':st.dataframe(summary,hide_index=True,width='stretch')
   elif entry['tool']=='incident':
    for item in summary:
     st.write(DATASET_NAMES[item['dataset']]+' ? '+item['incident_id']);st.dataframe([{'Task':key.replace('_',' '),**value} for key,value in item['tasks'].items()],hide_index=True,width='stretch')
   elif entry['tool']=='knowledge':view.evidence_items((entry['result']['response'].get('result') or {}).get('evidence',[]),'reviewer_evidence_'+mission['id']+'_'+entry['id'])
   elif entry['tool'].startswith('search_'):st.write(str(summary['total_matching'])+' historical matches. Showing up to ten discovered records.');st.dataframe(summary['returned'],hide_index=True,width='stretch')
   else:
    st.write('Hypothetical constraint check');st.dataframe([summary.get('requested_bundle') or {}],hide_index=True,width='stretch')
    st.write('Declared budget INR: '+str(summary.get('budget_inr','Not recorded')))
    for key,title in [('feasible_bundles','Alternatives within the declared hypothetical constraints'),('rejected_bundles','Bundles outside the declared hypothetical constraints')]:
     bundles=summary.get(key,[]);st.write(title)
     if bundles:st.dataframe([{'Actions':', '.join(x.get('action_ids',[])),'Assumed cost INR':x.get('assumed_total_cost_inr'),'Permitted':x.get('permitted'),'Reasons':', '.join(x.get('reasons',[]))} for x in bundles],hide_index=True,width='stretch')
     else:st.caption('None returned in the bounded tool summary. Inspect the exact service output for coverage.')
    available=summary.get('no_action_option_available');st.caption('No-action option: '+('available for review' if available is True else 'not available' if available is False else 'not recorded')+'. No response has been authorized or executed.')
    if summary.get('alternatives_truncated'):st.caption('Only the first sixteen bundles per list are shown; exact service output retains the full result.')
 with st.expander('Technical decision trace and exact service outputs'):st.json(mission)
 st.caption('Citations and numeric surface checks do not prove semantic support. No external actions were executed.')

def investigation(runtime,catalog):
 head('Investigation room','Describe the operational question. The agent chooses permitted tools, examines their outputs and either prepares a draft or asks for missing evidence.')
 st.write('Selected orders: '+(', '.join(case()['orders']) or 'None yet ? the agent can search the catalog.'))
 st.write('Selected messages: '+str(len(case()['incidents'])))
 if case()['orders']:
  focus=st.selectbox('Inspect selected order in this investigation',case()['orders'],key='_reviewer_focus_order')
  order_details(runtime,catalog,focus)
  associated=case()['associations'].get(focus,[])
  st.caption('Messages explicitly associated with this order: '+(', '.join(associated) or 'None. The agent must not assume the other selected messages affected it.'))
 st.button('Assess investigation shipments now',disabled=not case()['orders'] or not allowed('shipment'),on_click=lambda:guard(lambda:analyze_orders(runtime,catalog)))
 st.button('Classify investigation messages now',disabled=not case()['incidents'] or not allowed('triage'),on_click=lambda:guard(lambda:analyze_incidents(runtime,catalog)))
 for choice in case()['incidents']:
  response=case()['incident_results'].get(choice['id'])
  if response:
   st.subheader(DATASET_NAMES[choice['dataset']]+' / '+choice['id']);view.incident(response,'value_investigation_'+choice['id'])
 st.button('Continue to response planning',on_click=navigate,args=('Response planning',))
 st.button('Continue to review and reports',on_click=navigate,args=('Reports & research',))
 st.caption('Existing associations are hypotheses: '+('; '.join(key+' ? '+str(len(value))+' messages' for key,value in case()['associations'].items()) or 'None'))
 provider_controls()
 objective=st.text_area('What do you want to investigate?',value=case()['objective'] or DEFAULT_OBJECTIVE,max_chars=2000,key='_reviewer_objective')
 st.caption('Examples: ?Which selected orders need carrier confirmation?? ? ?Does this message provide enough evidence to link a flood to my shipment?? ? ?Find guidance for a flood-response logistics assessment.?')
 confirmed=st.checkbox('I approve this bounded investigation and confirm that its objective, selected records and tool summaries contain only public or synthetic information',key='_reviewer_agent_consent')
 run=st.button('Start agent investigation',type='primary',disabled=not allowed('generate') or not confirmed or '_reviewer_provider' not in st.session_state)
 if run:
  def execute():
   permission('generate');value=deepcopy(case())
   if len(value['missions'])>=8:raise ServiceFault('CASE_CAPACITY','Download this revision before starting another mission')
   value['objective']=objective
   context=investigation_context(catalog,value);context['prior_brief']=value['missions'][-1].get('question','') if value['missions'] else ''
   with st.status('Investigation in progress',expanded=True) as status:
    result=Investigation(runtime,local_catalog(catalog),st.session_state['_reviewer_provider'],authorize=permission,on_progress=status.write).run(objective,context,confirmed=True,prior=value['missions'][-1] if value['missions'] else None)
    status.update(label='Investigation results retained',state='complete')
   for entry in result.get('evidence',[]):
    if entry['tool']=='shipment':
     for item in entry['result']:value['shipment_results'][item['id']]=item['response']
    elif entry['tool']=='incident':
     for item in entry['result']:value['incident_results'][item['id']]=item['response']
    elif entry['tool']=='scenario':value['scenario_result']=entry['result']
   value['missions'].append(result);value['stage']='Awaiting information' if result['status']=='awaiting_user' else 'Investigating';store(value);st.session_state['_reviewer_run_pick']=len(value['missions'])-1
  guard(execute)
 response_inspection()
 if case()['missions']:
  missions=case()['missions'];labels={index:'Run '+str(index+1)+' | '+mission['status'].replace('_',' ')+' | '+mission['objective'][:100] for index,mission in enumerate(missions)}
  selected=st.selectbox('Investigation run',list(range(len(missions)))[::-1],format_func=labels.__getitem__,key='_reviewer_run_pick');render_mission(missions[selected],catalog)
  st.caption('For a follow-up, update the objective with the requested information and start another bounded investigation. Existing tool findings are reused only when the selected orders, messages and scenario are unchanged. Earlier runs remain in this case.')
 else:st.info('No agent run yet. You can assess shipments, classify messages and retrieve guidance without an OpenRouter key.')


def planning(runtime,catalog):
 head('Response planning','Compare the response you are considering against a declared budget, available contacts and approvals. Costs are illustrative assumptions.')
 labels={'MONITOR':'Monitor and gather information ? INR 0','CARRIER_CONFIRMATION':'Request carrier confirmation ? INR 250','EXPEDITED_REVIEW':'Operations review of expediting ? INR 500','ALTERNATIVE_QUOTE':'Request an alternative quote ? INR 1,000'}
 if st.session_state.get('_value_plan_case')!=case()['id']:
  preset=case().get('scenario') or {};st.session_state['_value_plan_budget']=float(preset.get('budget_inr',750));st.session_state['_value_plan_actions']=preset.get('requested_actions',['CARRIER_CONFIRMATION','EXPEDITED_REVIEW']);st.session_state['_value_plan_contacts']=preset.get('available_contacts',['carrier']);st.session_state['_value_plan_approval']='operations' in preset.get('approvals',[]);st.session_state['_value_plan_exposure']=preset.get('exposure',{}).get('status','unknown');st.session_state['_value_plan_case']=case()['id']
 with st.form('reviewer_planning'):
  budget=st.number_input('Hypothetical response budget ? INR',min_value=0.,max_value=1000000.,step=250.,key='_value_plan_budget')
  actions=st.multiselect('Response actions to compare',list(labels),format_func=labels.get,key='_value_plan_actions')
  contacts=st.multiselect('Contacts available for this scenario',['carrier','provider'],key='_value_plan_contacts');approval=st.checkbox('Assume operations approval is available ? hypothetical declaration',key='_value_plan_approval')
  target=st.selectbox('Order context',['Portfolio scenario']+case()['orders']);exposure=st.selectbox('Exposure assumption',['unknown','user_supplied','hypothetical'],key='_value_plan_exposure')
  submit=st.form_submit_button('Check response feasibility',type='primary',disabled=not allowed('planning'))
 if submit:
  def run():
   permission('planning');request={'hypothetical':True,'budget_inr':f'{budget:.2f}','requested_actions':actions,'available_contacts':contacts,'approvals':['operations'] if approval else [],'original':{} if target=='Portfolio scenario' else {'order_id':target},'overrides':{},'exposure':{'status':exposure}}
   response=runtime.scenario(request);value=deepcopy(case());value['scenario']=request;value['scenario_result']=response;value['stage']='Investigating';store(value)
  guard(run)
 response=case()['scenario_result']
 if response:
  value=response.get('result') or {}
  if response.get('error'):st.error(response['error']['message']);return
  bundle=value.get('requested_bundle') or {};accepted=bundle.get('permitted',False)
  (st.success if accepted else st.warning)('Requested response fits the declared constraints.' if accepted else 'Requested response needs changes before it fits the declared constraints.')
  view.cards([('Assumed response cost','INR '+str(bundle.get('assumed_total_cost_inr','Unavailable')),'Illustrative action costs'),('Budget','INR '+str(value.get('budget_inr')),'Operator scenario'),('Feasibility','Permitted in scenario' if accepted else 'Not permitted in scenario','No real authorization or execution')])
  rows=[{'Action':labels[x['action_id']].split(' ? ')[0],'Assumed cost INR':float(x['assumed_cost_inr']),'Within prerequisites':x['permitted'],'Reason':', '.join(x['reasons'])} for x in value.get('action_decisions',[])]
  st.dataframe(rows,hide_index=True,width='stretch')
  if rows:
   fig=go.Figure(go.Waterfall(x=[x['Action'] for x in rows]+['Total'],measure=['relative']*len(rows)+['total'],y=[x['Assumed cost INR'] for x in rows]+[0],connector={'line':{'color':'#b6c6d0'}}));fig.add_hline(y=float(value['budget_inr']),line_dash='dash',annotation_text='Declared budget');fig.update_layout(title='Response cost build-up versus budget',height=330,yaxis_title='Illustrative INR');st.plotly_chart(fig,width='stretch')
  for reason in bundle.get('reasons',[]):st.write('? '+reason.replace('_',' ').replace(':',' / '))
  st.info('Next: obtain missing confirmation or approval, adjust the selected response, then review the evidence. A feasible scenario does not establish that an action will reduce delay.')
  with st.expander('Exact-decimal constraint results and scenario provenance'):st.json(response)

def knowledge(runtime,catalog):
 head('Knowledge library','Search the existing public logistics and preparedness sources. Inspect source passages before applying them to your investigation.')
 question=st.text_area('What guidance do you need?',value='What should a humanitarian logistics assessment investigate before a response is planned?',max_chars=2000,key='_reviewer_knowledge_question')
 scope=st.selectbox('Evidence scope',['operational_guidance','project_policy','mixed'],format_func=lambda x:{'operational_guidance':'External operational guidance','project_policy':'Project methods and boundaries','mixed':'Both ? keep source types separate'}[x])
 if st.button('Find guidance',type='primary'):
  def search():permission('retrieve');st.session_state['_reviewer_knowledge_result']=runtime.knowledge(question,scope)
  guard(search)
 response=st.session_state.get('_reviewer_knowledge_result')
 if response:
  if response.get('error'):st.error(response['error']['message']);return
  evidence=(response.get('result') or {}).get('evidence',[])
  st.write(str(len(evidence))+' source excerpts retrieved.')
  if not evidence:st.info('No accepted supporting excerpts. Narrow the question, clarify the operational context or provide relevant evidence; do not assume the answer.')
  view.evidence_items(evidence,'reviewer_knowledge')
  with st.expander('Retrieval configuration, scores and provenance'):st.json(response)
 st.caption('MiniLM embeddings, FAISS and lexical retrieval run locally. Retrieval does not require an OpenRouter key. The investigation agent can refine a search and combine retrieved guidance with tool findings.')

def report_workspace(runtime,catalog):
 head('Review, reports and research','Preserve a readable decision record, continue a fresh revision and inspect the evidence behind the application.')
 review,downloads,history,research=st.tabs(['Operator review','Download reports','Continue from history','Research evidence'])
 with review:
  st.write('Current stage: '+case()['stage']);note=st.text_area('Review note ? what have you confirmed, and what remains open?',max_chars=2000,key='_reviewer_review_note')
  decision=st.selectbox('Review outcome',['Awaiting information','Reviewed','Investigating'])
  if st.button('Record operator review',disabled=not allowed('review')):
   def save():
    permission('review');value=deepcopy(case())
    if not note.strip():raise ServiceFault('REVIEW_NOTE','Explain the review outcome')
    value['notes']=(value['notes']+[note])[-10:];value['stage']=decision;store(value)
   guard(save)
   st.rerun()
  for text in case()['notes']:st.write('? '+text)
  st.caption('A recorded review is an operator decision within this application. It is not carrier confirmation, verified exposure or permission to execute an external action.')
 with downloads:
  st.write('Reports explain shipment assessments, incident findings, response feasibility, agent activity and unresolved questions. The JSON archive is for technical audit and continuation.')
  package=archive(case(),catalog.manifest['database_sha256'],{'orders':{key:value for key,value in st.session_state['_reviewer_orders'].items() if key in case()['orders']},'incidents':{key:value for key,value in st.session_state['_reviewer_incidents'].items() if key in {x['id'] for x in case()['incidents']}}});st.download_button('Download complete investigation archive',canonical(package),file_name='chainshield-'+case()['id']+'.reviewer.json',mime='application/json')
  if st.button('Prepare readable HTML, PDF and Word reports'):
   def prepare():permission('read');st.session_state['_reviewer_reports']=build_reports(case())
   guard(prepare)
  reports=st.session_state.get('_reviewer_reports',{})
  for extension,mime in [('html','text/html'),('pdf','application/pdf'),('docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document')]:
   if extension in reports:st.download_button('Download '+extension.upper(),reports[extension],file_name='chainshield-investigation.'+extension,mime=mime)
  st.caption('Selected user-supplied input records are included for continuation. They remain user supplied and are validated again; historical predictions, reviews and credentials are never restored as current findings.')
 with history:
  upload=st.file_uploader('Reviewer investigation archive ? up to 8 MB',type=['json'],max_upload_size=8,key='_reviewer_history_upload')
  if st.button('Validate and inspect history',disabled=upload is None):
   def inspect():permission('read');st.session_state['_reviewer_history']=load_archive(upload.getvalue(),catalog.manifest['database_sha256'])
   guard(inspect)
  historical=st.session_state.get('_reviewer_history')
  if historical:
   st.warning('Uploaded history is user supplied. Checksum consistency does not authenticate its findings or review claims.')
   st.write('Historical objective: '+historical['case']['objective']);st.write('Historical revision: '+str(historical['case']['revision']))
   with st.expander('Inspect historical payload'):st.json(historical)
   confirmed=st.checkbox('I have downloaded my current work and want a fresh revision with no restored findings or approvals')
   if st.button('Continue as fresh investigation',disabled=not confirmed or not allowed('analyze')):
    def resume():
     permission('analyze');inputs=historical['inputs'];source=SessionCatalog(catalog,{**st.session_state['_reviewer_orders'],**inputs['orders']},{**st.session_state['_reviewer_incidents'],**inputs['incidents']});continued=continue_case(historical,source);st.session_state['_reviewer_orders'].update(inputs['orders']);st.session_state['_reviewer_incidents'].update(inputs['incidents']);store(continued);st.session_state['_reviewer_domain']=False;st.session_state.pop('_reviewer_objective',None);st.success('Fresh revision created. Rerun assessments and review assumptions before using the findings.')
    guard(resume)
 with research:
  overview=runtime.overview();st.dataframe(overview['metrics'],hide_index=True,width='stretch')
  st.warning('CrisisMMD humanitarian classification remains a material limitation. Strong mixed-source scores do not establish transfer to every unseen event. The original final-test shipment score below belongs to the frozen shipping-profile model; the richer temporal-backtest estimator has separate evidence in Value evidence & guided cases.')
  docs=Path(runtime.root)/'docs/research-v2'
  choices=sorted(x for x in docs.rglob('*.html') if x.is_file())
  if choices:
   chosen=st.selectbox('Illustrated research report',choices,format_func=lambda x:str(x.relative_to(docs)));st.download_button('Download selected research report',chosen.read_bytes(),file_name=chosen.name,mime='text/html')
  st.dataframe([{'Dataset':DATASET_NAMES[key],'Catalog records':value,'Partition counts':str(catalog.manifest['partitions'][key])} for key,value in catalog.manifest['records'].items()],hide_index=True,width='stretch')
  with st.expander('Research freeze and catalog provenance'):st.json(overview);st.json(catalog.manifest)

def earlier(runtime,catalog):
 runtime=getattr(runtime,'base',runtime)
 head('Earlier preview capabilities','The previous replay, sandbox, comparison, audit and continuity tools remain available while the integrated reviewer workflow is validated.')
 st.caption('This workspace uses its own original 24-order replay / synthetic boards. It does not change the broader investigation selections.')
 st.radio('Earlier source mode',legacy.MODES,key='v4_mode');legacy.initialize(Path(runtime.root));rows=legacy.order_picker_rows(legacy.board());st.selectbox('Earlier preview selected order',[x['order_id'] for x in rows],key='v4_order_'+legacy.slug())
 page=st.selectbox('Earlier workspace',legacy.PAGES+('Live guidance','Continuity & reports'),key='v4_page')
 if page=='Live guidance':
  ledger=st.session_state['_reviewer_ledger'];st.session_state[COUNT]=max(ledger['attempts'],st.session_state.get(COUNT,0));legacy.live_guidance(Path(runtime.root),runtime);ledger['attempts']=st.session_state.get(COUNT,0)
 elif page=='Continuity & reports':legacy.continuity_workspace(Path(runtime.root))
 else:{'Mission control':legacy.mission_control,'Source portfolio':legacy.portfolio,'Agent workspace':lambda rt:legacy.agent_workspace(rt,legacy.get_missions(str(runtime.root))),'Evidence & provenance':legacy.evidence_provenance,'Research & audit':legacy.research_audit}[page](runtime)

def signout():
 provider=st.session_state.pop('_reviewer_provider',None)
 if provider:provider.close()
 logout(st.session_state)
@st.fragment(run_every=60)
def watch():
 from chainshield.dashboard.release.auth import authorize
 try:authorize(st.session_state.get(AUTH),legacy.trusted_config(),'read')
 except ServiceFault:signout();st.rerun(scope='app')

def main(root):
 st.set_page_config(page_title='ChainShield | Value release',page_icon=':material/local_shipping:',layout='wide');root=Path(root).resolve()
 try:
  load_release_policy(root);legacy.login_gate();watch();identity=permission('read')
  if identity.account == "app_admin_01" and identity.role == "app_admin":
   st.markdown("""
   <style>
   [data-testid="stAppToolbar"],
   [data-testid="stToolbar"],
   [data-testid="stMainMenu"] {
       display: none !important;
   }
   </style>
   """, unsafe_allow_html=True)
  if '_reviewer_case' not in st.session_state:st.session_state['_reviewer_case']=fresh()
  for key,default in [('_reviewer_orders',{}),('_reviewer_incidents',{}),('_reviewer_ledger',{'attempts':0,'reported_cost_usd':0.})]:
   if key not in st.session_state:st.session_state[key]=default
  ledger=st.session_state['_reviewer_ledger'];ledger['attempts']=max(ledger['attempts'],st.session_state.get(COUNT,0))
  st.markdown('<style>'+(Path(__file__).parents[1]/'v4/theme.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
  runtime,catalog=resources(str(root),(root/'data/reviewer/manifest.json').stat().st_mtime_ns)
  st.sidebar.title('ChainShield');st.sidebar.caption('Operations & investigation');st.sidebar.write(identity.account+' ? '+identity.role.replace('_',' '));st.sidebar.button('Sign out',on_click=signout)
  pages=PAGES
  if st.session_state.get('_reviewer_page') not in pages:st.session_state['_reviewer_page']=pages[0]
  page=st.sidebar.radio('Workspace',pages,key='_reviewer_page');st.sidebar.divider();st.sidebar.write('Current investigation');st.sidebar.caption(str(len(case()['orders']))+' orders ? '+str(len(case()['incidents']))+' messages ? '+case()['stage']);st.sidebar.caption('Session memory only. Download reports and the archive before leaving.')
  if st.sidebar.button('Start a new investigation',disabled=not allowed('analyze')):
   permission('analyze');store(fresh());st.session_state.pop('_reviewer_objective',None);st.rerun()
  from .evidence import render as render_evidence
  import sys
  dispatch(page,runtime,catalog,render_evidence,sys)
  if identity.account=='app_admin_01' and identity.role=='app_admin':
   from chainshield.chat.page import render_bubble
   render_bubble(runtime,root,legacy.trusted_config)
  st.session_state[COUNT]=max(st.session_state.get(COUNT,0),ledger['attempts'])
 except ServiceFault as error:st.error(error.code+': '+error.message)
 except FileNotFoundError:st.error('Required reviewer assets are missing. Complete the catalog build and deployment checks before running this candidate.')

def dispatch(page,runtime,catalog,render_evidence,sys):
  {'Value evidence & guided cases':lambda rt,cat:render_evidence(rt,cat,sys.modules[__name__]),'Operations overview':overview,'Shipment portfolio':shipments,'Incident desk':incidents,'Investigation room':investigation,'Response planning':planning,'Knowledge library':knowledge,'Reports & research':report_workspace,'Earlier preview capabilities':earlier}[page](runtime,catalog)
