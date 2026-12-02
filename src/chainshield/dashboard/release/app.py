"""Version 4: connected, provenance-first source replay and bounded agent missions."""
from pathlib import Path
from copy import deepcopy
import sys,json,html
import streamlit as st
import plotly.graph_objects as go
from chainshield.services.types import ServiceFault
from chainshield.agents.missions import MISSIONS,prepare_plan,MissionWorkflow
from ..controller import DashboardRuntime,local_review_allowed
from ..v2 import presentation as view
from ..v2.analysis import compare_shipping,research_snapshot
from ..v2.app import batch_view
from ..v3.operations import portfolio_rows,signal_rows,planning_input,set_links,review_stage,TRANSITIONS,bounded
from ..v4.catalog import MODES,load_catalog,create_board,analyze_source,provenance_rows,build_request,save_mission,reference_rows
from .context import SCOPES,inspection,remember,message_options,selected_signals,associate,replace_associations,order_picker_rows
PAGES=('Mission control','Source portfolio','Agent workspace','Evidence & provenance','Research & audit')

@st.cache_resource(show_spinner=False)
def get_runtime(root):return DashboardRuntime(root)
@st.cache_resource(show_spinner=False)
def get_missions(root):return MissionWorkflow(get_runtime(root).workflow)
def mode():return st.session_state['v4_mode']
def slug():return 'replay' if mode()=='Dataset replay' else 'sandbox'
def board():return st.session_state['_cs4_boards'][mode()]
def oid():return st.session_state['v4_order_'+slug()]
def prefix(name):return 'v4_'+slug()+'_'+oid()+'_'+name
def active_order():return next(x for x in board()['shipments'] if x['order_id']==oid())
def store(value):
    guard_store(value)
    boards=dict(st.session_state['_cs4_boards']);boards[mode()]=value;st.session_state['_cs4_boards']=boards

def initialize(root):
    if '_cs4_boards' not in st.session_state:st.session_state['_cs4_boards']={}
    manifest,sha=load_catalog(root,mode())
    if mode() not in st.session_state['_cs4_boards']:store(create_board(manifest,sha,mode()))
    if board()['manifest_sha256']!=sha:raise ServiceFault('V4_SESSION','Pinned source bundle changed; start a reviewed fresh session')

def navigate(page):st.session_state['v4_page']=page

def safe(fn):
    try:return fn()
    except ServiceFault as error:st.error(error.code+': '+error.message)
    except Exception:st.error('V4_ACTION_FAILED: This action did not complete consistently; no substitute finding was created.')
    return None

def context():
    item=active_order();source=item.get('provenance',{})
    st.markdown('<div class="cs-context"><b>'+html.escape(mode())+'</b> | '+html.escape(oid())+' | '+html.escape(item.get('original_order_date','No recorded date'))+' | '+html.escape(source.get('dataset','Synthetic context'))+' | '+html.escape(source.get('partition','No reference partition'))+'</div>',unsafe_allow_html=True)

def analyze(runtime):
    permission('analyze')
    progress=st.progress(0,text='Preparing source-bound tools');value=analyze_source(runtime,board(),lambda name,done,total:progress.progress(done/total,text=name+' / '+str(done)+' of '+str(total)));store(value);st.success('Source-mode findings computed. Recorded outcomes were not supplied to the model tools.')

def mission_control(runtime):
    view.hero('Mission control','Start with actual source records, choose the operational question, approve the tool plan and inspect a source-linked briefing.','CHAINSHIELD V4 / '+mode().upper())
    st.info('Historical development-record replay. Labels are source annotations, not verified events or new final-test evidence.' if mode()=='Dataset replay' else 'Hypothetical sandbox. These orders/messages are synthetic and have no recorded ground-truth outcomes.')
    view.cards([('Source orders',len(board()['shipments']),'Actual DataCo records' if mode()=='Dataset replay' else 'Synthetic orders'),('Source messages',len(board()['signals']),'India-Nepal + CrisisMMD'),('Computed orders',len(board()['shipment_results']),'No prefilled prediction scores'),('Agent missions',sum(len(x) for x in board()['mission_records'].values()),'Actual completed/failed mission records')])
    with st.container(border=True):
        st.checkbox('I understand the source scope and that this is a research demonstration',key='v4_ack_'+slug())
        if st.button('Analyze this source mode',type='primary',disabled=not st.session_state.get('v4_ack_'+slug(),False),key='v4_analyze_'+slug()):safe(lambda:analyze(runtime))
    a,b=st.columns([3,2])
    with a:
        st.subheader('Choose a mission')
        st.write('Shipment investigation combines risk, selected signals, evidence and optional planning. Signal triage omits shipment/planning tools. Response feasibility runs evidence and constraints. Prediction audit omits retrieval/planning and compares available references only after inference.')
        st.button('Open agent workspace',on_click=navigate,args=('Agent workspace',),type='primary');st.button('Inspect source records first',on_click=navigate,args=('Source portfolio',))
    with b:
        st.subheader('Evidence boundaries');st.write('No automatic shipment-disaster link or external action. Model tools exclude outcome labels. Live written guidance is a separate, explicit session-key action.')
    rows=portfolio_rows(board());display=[{'Order':x['Order'],'Source date':next(y.get('original_order_date','Not supplied') for y in board()['shipments'] if y['order_id']==x['Order']),'Shipping mode':x['Shipping mode'],'Late-risk estimate':f'{x["Late-risk estimate"]:.1%}' if x['Late-risk estimate'] is not None else 'Not computed','Model state':x['Model state']} for x in rows[:12]];st.dataframe(display,hide_index=True,width='stretch')

def portfolio(runtime):
    view.hero('Source portfolio','Inspect the actual fields and source record before following a model result into an investigation.');context()
    orders,messages,references,compare=st.tabs(['Order records','Dataset messages','Recorded labels vs predictions','Hypothetical input profiles'])
    with orders:
        st.caption('Portfolio source inventory below; the selected-order fields and prediction follow it.');st.dataframe(provenance_rows(board()),hide_index=True,width='stretch');item=active_order();a,b=st.columns(2);a.write('Preserved source fields');original=deepcopy(item.get('original_values',item))
        if not board()['analyzed']:
            for key in ['label','reference','recorded_outcome']:original.pop(key,None)
        a.json(original);b.write('Prediction input allowlist');b.json({k:item[k] for k in ['order_id','shipping_mode','scheduled_shipping_days']})
        response=board()['shipment_results'].get(oid())
        if response and view.ready(response):view.prediction(response['result'],prefix('source_prediction'))
        st.caption('Source dates/outcomes remain reference context. Customer identifiers, names, addresses, emails, passwords and precise coordinates are not included.')
    with messages:
        order_messages()
    with references:
        if not board()['analyzed']:st.info('Analyze this source mode first. Recorded labels are compared after inference.')
        elif mode()!='Dataset replay':st.info('Synthetic examples have no recorded reference outcomes. No match score is fabricated.')
        else:
            st.caption('Whole replay sample: this table and its charts are portfolio-wide. The sidebar order does not filter them.');rows=reference_rows(board());st.dataframe(rows,hide_index=True,width='stretch')
            counts={'Reference match':sum(x['Reference match'] for x in rows),'Reference mismatch':sum(not x['Reference match'] for x in rows)};fig=go.Figure(go.Bar(x=list(counts),y=list(counts.values()),marker_color=['#176b87','#bf7659']));fig.update_layout(height=260,yaxis_title='Selected reference comparisons',margin={'t':10});st.plotly_chart(fig,key='v4_reference_counts',width='stretch');st.caption('Selected development-example diagnostics, not a representative accuracy estimate. A label match does not override model-review requirements or verify event truth.')
            pairs=[]
            for item in board()['shipments']:
                result=(board()['shipment_results'].get(item['order_id']) or {}).get('result') or {};risk=result.get('details',{}).get('late_risk_probability')
                if risk is not None:pairs.append((item,risk))
            fig=go.Figure()
            for label,color in [(0,'#176b87'),(1,'#bf7659')]:
                selected=[(x,p) for x,p in pairs if x.get('recorded_outcome')==label];fig.add_scatter(x=[x['original_order_date'] for x,p in selected],y=[p for x,p in selected],text=[x['order_id'] for x,p in selected],mode='markers',name='Recorded outcome '+str(label),marker={'color':color,'size':10})
            fig.update_layout(height=290,xaxis_title='Preserved original date (not a prediction feature)',yaxis={'range':[0,1],'tickformat':'.0%','title':'Historical late-risk estimate'},margin={'t':10});st.plotly_chart(fig,key='v4_replay_scatter',width='stretch')
    with compare:
        st.caption('These are separate hypothetical mode/day profiles; the actual dataset record is never changed. No causal benefit or recommended carrier switch is inferred.')
        if st.button('Compare supported hypothetical profiles',key=prefix('compare')):
            def run():
                permission('compare')
                response=compare_shipping(runtime,{k:active_order()[k] for k in ['order_id','shipping_mode','scheduled_shipping_days']},True);value=deepcopy(board());value['cases'][oid()]['comparison']=response;store(bounded(value))
            safe(run)
        if board()['cases'][oid()]['comparison']:batch_view(board()['cases'][oid()]['comparison'],prefix('profiles'))

def invalidate_message_plan():
    for key in list(st.session_state):
        if key.startswith('v4_approve_') or key in {prefix('approval'),prefix('review_target_New'),prefix('review_target_Investigating')}:st.session_state.pop(key,None)

def synchronize_messages(value,preferred=None):
    changed=value['cases'][oid()]['context_revision']!=board()['cases'][oid()]['context_revision'];store(value)
    selected=selected_signals(value,oid())
    for dataset,name in [('india_nepal','mission_india'),('crisismmd','mission_crisis')]:st.session_state[prefix(name)]=selected.get(dataset)
    if changed:invalidate_message_plan()
    ids=value['cases'][oid()]['linked_signals'];choice=preferred if preferred in ids else ids[0] if ids else None;remember(st.session_state,value,oid(),SCOPES[0] if ids else SCOPES[1],choice)
    st.session_state[prefix('context_scope')]=SCOPES[0] if ids else SCOPES[1]
    # Inspection widgets may already exist in a previous page; callbacks run before rendering.
    st.session_state[prefix('context_message_0')]=choice if ids else None
    st.session_state['_release_context_notice']='Order message context updated; association status: '+value['cases'][oid()]['association']+'. Shipment predictions are unchanged.'

def associate_message(order_id,signal_id,remove=False):
    try:
        permission('analyze')
        if order_id!=oid():raise ServiceFault('CONTEXT_ORDER','Selected order changed; inspect its current messages before associating')
        synchronize_messages(associate(board(),oid(),signal_id,remove=remove),None if remove else signal_id)
    except ServiceFault as error:st.session_state['_release_context_notice']=error.code+': '+error.message

def agent_messages_changed(order_id,changed_dataset):
    try:
        permission('analyze')
        if order_id!=oid():raise ServiceFault('CONTEXT_ORDER','Selected order changed; review its message selections')
        defaults=selected_signals(board(),order_id);mapping={dataset:st.session_state.get(prefix(name),defaults.get(dataset)) for dataset,name in [('india_nepal','mission_india'),('crisismmd','mission_crisis')]};synchronize_messages(replace_associations(board(),order_id,[sid for sid in mapping.values() if sid]),mapping.get(changed_dataset))
    except ServiceFault as error:st.session_state['_release_context_notice']=error.code+': '+error.message

def message_scope_changed(order_id):
    try:
        permission('read')
        if order_id!=oid():raise ServiceFault('CONTEXT_ORDER','Order changed; inspect the current message scope')
        scope=st.session_state[prefix('context_scope')];saved_scope,choice=inspection(st.session_state,board(),oid(),scope);remember(st.session_state,board(),oid(),scope,choice)
    except ServiceFault as error:st.session_state['_release_context_notice']=error.code+': '+error.message

def inspected_message_changed(order_id,scope):
    try:
        permission('read')
        if order_id!=oid():raise ServiceFault('CONTEXT_ORDER','Order changed; choose its current message')
        remember(st.session_state,board(),oid(),scope,st.session_state.get(prefix('context_message_'+str(SCOPES.index(scope)))))
    except ServiceFault as error:st.session_state['_release_context_notice']=error.code+': '+error.message

def order_messages():
    case=board()['cases'][oid()];associated=case['linked_signals'];st.subheader('Incident context for order '+oid());st.caption('Associated messages: '+str(len(associated))+' | Association status: '+case['association']+' | Shipment risk is computed independently.')
    if not associated:st.info('No incident associated yet. Browse the incident library and explicitly choose a message for this order assessment.')
    if '_release_context_notice' in st.session_state:st.info(st.session_state.pop('_release_context_notice'))
    saved_scope,saved_choice=inspection(st.session_state,board(),oid());scope=st.radio('Message scope',SCOPES,index=None if prefix('context_scope') in st.session_state else SCOPES.index(saved_scope),key=prefix('context_scope'),horizontal=True,on_change=message_scope_changed,args=(oid(),));options=message_options(board(),oid(),scope)
    rows=signal_rows(board());rows=[row for row in rows if row['Signal'] in options];st.dataframe([{'Signal':row['Signal'],'Dataset':row['Dataset'],'Source event / context':row['Demo region'],'Review':row['Review']} for row in rows],hide_index=True,width='stretch')
    st.caption('Library records are not automatically relevant to the selected shipment.' if scope==SCOPES[1] else 'These messages were explicitly associated with this order; the connection remains unverified.')
    if saved_scope!=scope or saved_choice not in options:saved_choice=options[0] if scope==SCOPES[0] and options else None
    sid=st.selectbox('Inspect source message',[None]+options,index=None if prefix('context_message_'+str(SCOPES.index(scope))) in st.session_state else ([None]+options).index(saved_choice),format_func=lambda x:x or 'Choose a message for this order',key=prefix('context_message_'+str(SCOPES.index(scope))),on_change=inspected_message_changed,args=(oid(),scope))
    if sid is None:st.caption('Select a message to display its classification results. No default incident or relationship is invented.');return
    item=next(x for x in board()['signals'] if x['signal_id']==sid);is_associated=sid in associated;st.caption('ORDER '+oid()+' | MESSAGE '+sid+' | '+item['dataset']+' | '+('ASSOCIATED / '+case['association'] if is_associated else 'INSPECTION ONLY / NOT ASSOCIATED'));st.text(item['text'])
    can_link='analyze' in ROLES[permission('read').role]
    st.button('Use this message for this order assessment',key=prefix('associate_'+sid),disabled=not can_link,on_click=associate_message,args=(oid(),sid))
    if is_associated:st.button('Remove this order-message association',key=prefix('dissociate_'+sid),disabled=not can_link,on_click=associate_message,args=(oid(),sid,True))
    st.caption('Associations are hypothetical analyst choices. Original source dates and annotations are unchanged; media links/images are not fetched.')
    with st.expander('Source row and annotations'):st.json({'provenance':item.get('provenance',{'origin':'synthetic'}),'annotation_records':item.get('annotation_records',[]) if board()['analyzed'] else 'Available after inference; withheld from model tools'})
    response=board()['signal_results'].get(sid)
    if response:view.incident(response,prefix('source_signal_'+sid))
    else:st.info('Analyze this source mode from Mission control to compute this message classification.')


def planning_controls():
    case=board()['cases'][oid()];seed=(case.get('planning') or {}).get('request') or {}
    a,b=st.columns(2);budget=a.text_input('Hypothetical budget (INR)',value=seed.get('budget_inr','500.00'),key=prefix('budget'));date=b.text_input('Hypothetical date override (optional)',value=seed.get('overrides',{}).get('scenario_order_date',''),key=prefix('date'))
    labels={'MONITOR':'Monitoring / 0','CARRIER_CONFIRMATION':'Carrier confirmation / 250','EXPEDITED_REVIEW':'Expedited review / 500','ALTERNATIVE_QUOTE':'Alternative quotation / 1000'};actions=st.multiselect('Requested action set (illustrative INR)',list(labels),default=seed.get('requested_actions',['CARRIER_CONFIRMATION','EXPEDITED_REVIEW']),format_func=labels.get,key=prefix('actions'));contacts=st.multiselect('Assumed contacts',['carrier','provider'],default=seed.get('available_contacts',['carrier']),key=prefix('contacts'));approval=st.checkbox('Operations approval is assumed for this scenario',value='operations' in seed.get('approvals',[]),key=prefix('approval'))
    return {'budget':budget,'actions':actions,'contacts':contacts,'operations':approval,'scenario_date':date}

def agent_workspace(runtime,missions):
    view.hero('Agent workspace','Approve a source-bound mission plan, watch real agent steps and connect each conclusion to model/evidence/constraint outputs.');context()
    if not board()['analyzed']:st.info('Analyze this source mode from Mission control before starting an agent mission.');return
    case=board()['cases'][oid()];goal=st.selectbox('Operational objective',MISSIONS,index=None if prefix('goal') in st.session_state else MISSIONS.index(case.get('last_mission',MISSIONS[0])),key=prefix('goal'));groups={ds:[x['signal_id'] for x in board()['signals'] if x['dataset']==ds] for ds in ['india_nepal','crisismmd']}
    selected={next(x['dataset'] for x in board()['signals'] if x['signal_id']==sid):sid for sid in case['linked_signals']}
    a,b=st.columns(2);india=a.selectbox('India-Nepal record (optional)',[None]+groups['india_nepal'],index=None if prefix('mission_india') in st.session_state else ([None]+groups['india_nepal']).index(selected.get('india_nepal')),format_func=lambda x:x or 'No message selected',key=prefix('mission_india'),on_change=agent_messages_changed,args=(oid(),'india_nepal'));crisis=b.selectbox('CrisisMMD record (optional)',[None]+groups['crisismmd'],index=None if prefix('mission_crisis') in st.session_state else ([None]+groups['crisismmd']).index(selected.get('crisismmd')),format_func=lambda x:x or 'No message selected',key=prefix('mission_crisis'),on_change=agent_messages_changed,args=(oid(),'crisismmd'))
    st.caption('Associating records is a hypothetical analyst choice; their dates, labels or locations do not establish a real shipment-disaster connection.')
    question=st.text_input('Guidance question',value=case.get('last_question','What carrier checks support road transport planning?'),max_chars=2000,key=prefix('question'));include_plan=st.checkbox('Include hypothetical response assumptions',value='planning' in ROLES[permission('read').role],key=prefix('include_plan'))
    with st.expander('Response assumptions and original-date boundary',expanded=goal=='Response feasibility'):controls=planning_controls()
    prepared=None
    try:
        ids=[x for x in [india,crisis] if x];temporary=set_links(board(),oid(),ids,'hypothetical');scenario=planning_input(temporary,oid(),**controls) if include_plan else None;request,refs,source=build_request(temporary,oid(),ids,question,scenario)
        if mode()=='Hypothetical sandbox':
            with st.expander('Optional synthetic shipment variation'):
                shipping=st.selectbox('Hypothetical shipping mode',['First Class','Second Class','Standard Class','Same Day'],index=['First Class','Second Class','Standard Class','Same Day'].index(request['shipment']['record']['shipping_mode']) if request['shipment']['record']['shipping_mode'] in ['First Class','Second Class','Standard Class','Same Day'] else 0,key=prefix('variation_mode'));days=st.number_input('Hypothetical scheduled days',min_value=0.0,value=float(request['shipment']['record']['scheduled_shipping_days']),key=prefix('variation_days'))
            request['shipment']['record'].update(shipping_mode=shipping,scheduled_shipping_days=days);source['shipment_variation']='user_supplied_hypothesis; baseline portfolio unchanged'
        prepared=prepare_plan(goal,request,source)
    except ServiceFault as error:st.warning(error.code+': '+error.message)
    if prepared:
        st.subheader('Proposed backend tool plan');st.dataframe([{'Tool':x['tool'],'Tasks':', '.join(x.get('model_tasks',[])),'Purpose':x['purpose']} for x in prepared['tools']],hide_index=True,width='stretch')
        with st.expander('Exact tool inputs and source binding (recorded labels excluded)'):st.json(prepared)
        approved=st.checkbox('Approve this exact agent plan',key='v4_approve_'+prepared['plan_sha256'])
        if st.button('Run approved agent mission',type='primary',disabled=not approved,key=prefix('run_mission')):
            selected_order=oid()
            def execute():
                with st.status('Executing approved agent plan',expanded=True) as status:
                    def observe(name,trace):status.update(label=name.replace('_',' ').capitalize());st.write(trace[-1]['agent']+' / '+trace[-1]['status'])
                    check_plan(prepared);response=missions.invoke(prepared,prepared['plan_sha256'],references=refs,observer=observe).to_dict();status.update(label='Mission returned: '+response['status'],state='complete' if not response.get('error') else 'error')
                store(save_mission(board(),selected_order,response))
            safe(execute)
    history=board()['mission_records'].get(oid(),[])
    if history:
        response=history[-1]
        if not view.ready(response):
            if response.get('result'):st.dataframe(response['result'].get('agent_trace',[]),hide_index=True)
            return
        value=response['result'];
        if set(value['plan']['source_context'].get('signal_ids',[]))!=set(board()['cases'][oid()]['linked_signals']):st.warning('This retained mission used different messages. Run a freshly approved plan for the current order context.')
        st.subheader('Agent briefing / '+value['status']);st.dataframe(value['briefing'],hide_index=True,width='stretch');brief,tools,comparison,trace=st.tabs(['Next review actions','Backend findings and charts','Recorded-label comparison','Agent trace & provenance'])
        with brief:
            for action in value['next_review_actions']:st.write('- '+action)
            st.caption('This briefing uses service facts. Use Live guidance for a separately requested, cited Luna draft.')
        with tools:view.workflow(value['execution'],prefix('mission_'+response['request_id']))
        with comparison:
            if value['reference_comparisons']:st.dataframe([{key:(str(item) if key in {'raw_prediction','recorded_label','reference_label'} and item is not None else item) for key,item in row.items()} for row in value['reference_comparisons']],hide_index=True,width='stretch');st.caption('Comparison occurs after inference and does not change predictions, calibration or source annotations.')
            else:st.info('No recorded reference comparison is available for these executed tasks or synthetic records.')
        with trace:st.dataframe(value['agent_trace'],hide_index=True,width='stretch');st.json(value['provenance']);st.json(value['plan']['source_context'])
        st.subheader('Record the human review handover');case=board()['cases'][oid()]
        with st.form(prefix('review_'+case['stage'])):
            target=st.selectbox('Next review state',sorted(TRANSITIONS[case['stage']]),key=prefix('review_target_'+case['stage']));note=st.text_area('Review observation',max_chars=2000,key=prefix('review_note_'+case['stage']));save=st.form_submit_button('Save review observation')
        if save:safe(lambda:(permission('review'),store(review_stage(board(),oid(),target,note))))
        for item in board()['cases'][oid()]['notes'][::-1]:st.caption(item['at']+' / user-supplied, not factual certification');st.text(item['text'])

def pin(item):
    permission('pin')
    value=deepcopy(board());case=value['cases'][oid()];items=case.setdefault('pinned_evidence',[])
    if any(x['citation_id']==item['citation_id'] for x in items):return
    if len(items)>=20:raise ServiceFault('V4_PIN_LIMIT','Twenty evidence pins maximum per order')
    items.append(deepcopy(item));store(bounded(value));st.success('Pinned the unchanged citation/source record for this order.')

def evidence_provenance(runtime):
    view.hero('Evidence and provenance','Trace original records, model inputs, retrieved passages and saved citations independently.');context()
    history=board()['mission_records'].get(oid(),[]);execution=(history[-1].get('result') or {}).get('execution',{}) if history else {};knowledge=((execution.get('result') or {}).get('knowledge') or board()['general_guidance'])
    st.caption('Most recent mission retrieval' if (execution.get('result') or {}).get('knowledge') else 'General source-mode assessment guidance; not retrieved for the latest mission')
    if knowledge and view.ready(knowledge):view.evidence_items(knowledge['result'].get('evidence',[]),prefix('evidence'),lambda x:safe(lambda:pin(x)))
    else:st.info('Run source analysis or a mission with a guidance question to retrieve evidence.')
    with st.expander('Pinned source excerpts'):view.evidence_items(board()['cases'][oid()].get('pinned_evidence',[]),prefix('pins'))
    item=active_order();st.subheader('Order source record');st.json({'original_values':item.get('original_values','Synthetic record; no observed outcome'),'provenance':item.get('provenance',{'origin':'synthetic'}),'manifest_sha256':board()['manifest_sha256']})
    st.subheader('Dataset attribution and restrictions')
    if board()['attributions']:st.dataframe(board()['attributions'],hide_index=True,width='stretch')
    else:st.caption('Synthetic demonstration inputs; trained-model/source attributions remain those of the project.')
    st.caption('CrisisMMD source metadata records CC BY-NC-SA 4.0; retain recorded source restrictions. This is a noncommercial academic demonstration, not a commercial-use clearance.')

def research_audit(runtime):
    view.hero('Research and mission audit','Keep recorded final-test evidence separate from the deliberately small development replay sample.');context();data=research_snapshot(runtime);st.dataframe(data['overview']['metrics'],hide_index=True,width='stretch')
    rows=data['overview']['metrics'];fig=go.Figure(go.Bar(y=[x['Dataset / task'] for x in rows],x=[x['Final macro-F1'] for x in rows],orientation='h',marker_color='#176b87'));fig.update_layout(height=350,xaxis={'range':[0,1],'title':'Recorded final-test macro-F1'},margin={'t':10});st.plotly_chart(fig,key='v4_final_scorecard',width='stretch')
    st.caption('Different tasks/cohorts are not directly comparable. Neural models remain research comparisons; these are the frozen runtime choices. CrisisMMD humanitarian performance remains a limitation.')
    history=board()['mission_records'].get(oid(),[])
    if history:
        selected=st.selectbox('Retained mission',[x['request_id'] for x in history][::-1],key=prefix('audit_mission'));record=next(x for x in history if x['request_id']==selected)
        with st.expander('Original mission plan, execution and reference comparison'):st.json(record)
    st.dataframe(board()['activity'][::-1],hide_index=True,width='stretch')
    with st.expander('Freeze, calibration review policy and source-mode integrity'):st.json(data['overview']);st.json({'source_mode':mode(),'manifest_sha256':board()['manifest_sha256'],'reference_labels_are_features':False,'live_generation':False})

from .auth import LoginLimiter,ROLES,MISSION_PERMISSION,accounts,authorize,load_release_policy
from .session import AUTH,VAULT,COUNT,require,logout,clear_key,configure_key,guidance

@st.cache_resource(show_spinner=False)
def login_limiter():return LoginLimiter()

def trusted_config():
    try:return {'accounts':st.secrets['accounts'].to_dict()}
    except Exception:raise ServiceFault('AUTH_CONFIGURATION','Configure admin-managed account hashes in Streamlit Secrets before use') from None

class KnowledgeAdapter:
    def __init__(self,tools):self.tools=tools
    def retrieve_guidance(self,question,*,source_scope,request_id):return self.tools.knowledge(question,source_scope,request_id)

def permission(action):return require(st.session_state,trusted_config(),action)

def check_plan(plan):
    permission(MISSION_PERMISSION[plan['mission']])
    request=plan['execution_request']
    for field,action in [('shipment','shipment'),('incidents','triage'),('scenario','planning'),('question','retrieve')]:
        if request.get(field):permission(action)


def guard_store(value):
    old=st.session_state.get('_cs4_boards',{}).get(value['source_mode'])
    if old:
        for identifier,case in value['cases'].items():
            prior=old['cases'][identifier]
            if case['notes']!=prior['notes'] or (case['stage']!=prior['stage'] and case['stage']!='Investigating'):permission('review')

def login_gate():
    try:config=trusted_config();accounts(config)
    except ServiceFault as error:st.error(error.message);st.stop()
    if AUTH in st.session_state:
        try:require(st.session_state,config,'read');return
        except ServiceFault as error:st.warning(error.message)
    st.title('ChainShield sign in');st.caption('Use your assigned business-role account. No public registration or default passwords.')
    with st.form('release_login',clear_on_submit=True):
        name=st.text_input('Account ID',max_chars=80);password=st.text_input('Password',type='password',max_chars=256);submit=st.form_submit_button('Sign in')
    if submit:
        try:
            identity=login_limiter().authenticate(config,name,password);logout(st.session_state);st.session_state[AUTH]=identity;st.rerun()
        except ServiceFault as error:st.error(error.message)
    st.stop()

def credential_panel(root,runtime):
    identity=permission('read')
    if 'generate' not in ROLES[identity.role]:return
    st.subheader('Private session key')
    st.caption('The key is held in this server session memory; never logged, exported or placed in a shared cache. Logout/expiry clears application references. Physical memory erasure is not guaranteed.')
    if VAULT in st.session_state:st.success('A session provider is configured. Key value is not displayed.')
    def set_key():
        try:configure_key(st.session_state,trusted_config(),root,st.session_state.get('_release_key_entry',''),KnowledgeAdapter(runtime.tools))
        except ServiceFault as error:st.session_state['_release_credential_notice']=error.message;st.session_state.pop('_release_key_entry',None)
        except Exception:clear_key(st.session_state);st.session_state['_release_credential_notice']='Credential setup could not complete safely'
    st.text_input('OpenRouter API key',type='password',key='_release_key_entry',max_chars=512)
    st.button('Use key in this session',on_click=set_key)
    st.button('Clear session key',on_click=lambda:clear_key(st.session_state))
    if '_release_credential_notice' in st.session_state:st.warning(st.session_state.pop('_release_credential_notice'))
    st.caption('No application request-count or USD cap. Provider credit and rate limits apply. Usage is tracked; no automatic retries.')

def live_guidance(root,runtime):
    view.hero('Live guidance','Retrieve public guidance or explicitly request a cited Luna draft. Predictions and scenario figures are never sent to the provider.')
    credential_panel(root,runtime)
    question=st.text_area('Public guidance question',value='What should a humanitarian logistics assessment investigate before a response is planned?',max_chars=2000,key='_release_question')
    confirmed=st.checkbox('I confirm this question contains only public or synthetic information',key='_release_public_consent')
    identity=permission('read');a,b=st.columns(2)
    def run(generate):
        response=guidance(st.session_state,trusted_config(),root,question,KnowledgeAdapter(runtime.tools),generate=generate,confirmed=confirmed)
        st.session_state['_release_guidance_result']=response
    if a.button('Retrieve without generation'):safe(lambda:run(False))
    if b.button('Request one Luna draft',disabled='generate' not in ROLES[identity.role] or not confirmed or VAULT not in st.session_state):safe(lambda:run(True))
    result=st.session_state.get('_release_guidance_result')
    st.caption('Attempts used: '+str(st.session_state.get(COUNT,0))+'. Each requested draft may incur provider charges. Human semantic/applicability review is required.')
    if result:
        if not view.ready(result):return
        value=result['result'];generation=value['generation'];st.write('Generation state: '+generation['state'])
        if generation.get('free_form_answer'):st.text(generation['free_form_answer'])
        if generation.get('failure_code'):st.warning(generation['failure_code']+'; no automatic retry. Retrieval and prior findings remain available.')
        view.evidence_items(value.get('retrieved_guidance',{}).get('evidence',[]),'release_guidance')
        with st.expander('Validation, citations and provider diagnostics'):st.json(value)

from .continuity import make_package,dump_package,load_package,continue_revision,canonical,MAX_BYTES
from .reports import build_reports

def retain_upload(raw,root):
    permission('read');package=load_package(raw,root);items=deepcopy(st.session_state.get('_release_imports',[]))
    if any(x['integrity']==package['integrity'] for x in items):st.info('This historical package is already retained.');return
    if len(items)>=3 or sum(len(canonical(x)) for x in items)+len(raw)>12000000:raise ServiceFault('IMPORT_CAPACITY','Keep at most three imported packages totalling 12 MB in a session')
    items.append(package);st.session_state['_release_imports']=items;st.success('Validated as user-supplied history; no current finding, review or approval was restored.')

def remove_import():
    try:
        permission('read');selected=st.session_state.get('_release_import_pick');st.session_state['_release_imports']=[item for item in st.session_state.get('_release_imports',[]) if item['integrity']['payload_sha256']!=selected];st.session_state.pop('_release_import_pick',None);st.session_state['_release_continue_confirm']=False
    except ServiceFault as error:st.session_state['_release_import_notice']=error.code+': '+error.message

def resume_import(root):
    try:
        permission('analyze')
        if not st.session_state.get('_release_continue_confirm'):raise ServiceFault('IMPORT_CONFIRM','Confirm replacement of the active source-mode board first')
        items=st.session_state.get('_release_imports',[]);digest=st.session_state.get('_release_import_pick');package=next(x for x in items if x['integrity']['payload_sha256']==digest)
        fresh,identifier=continue_revision(root,package);target=fresh['source_mode'];tag='replay' if target=='Dataset replay' else 'sandbox';boards=dict(st.session_state.get('_cs4_boards',{}));boards[target]=fresh
        for key in list(st.session_state):
            if key.startswith('v4_'+tag+'_') or key.startswith('v4_approve_') or key in {'v4_order_'+tag,'v4_goal_'+tag,'v4_signal_pick_'+tag,'v4_ack_'+tag,'_release_export','_release_report_buffers'}:st.session_state.pop(key,None)
        st.session_state['_cs4_boards']=boards;st.session_state['v4_mode']=target;st.session_state['v4_order_'+tag]=identifier;st.session_state['v4_page']='Mission control';st.session_state['_release_continue_confirm']=False;st.session_state['_release_continue_notice']='Fresh revision created. Historical results remain in the archive. Analyze again, review assumptions and approve a new plan.'
    except ServiceFault as error:st.session_state['_release_import_notice']=error.code+': '+error.message
    except Exception:st.session_state['_release_import_notice']='IMPORT_FAILED: The archive was not continued safely'

def continuity_workspace(root):
    permission('read');view.hero('Investigation continuity','Download your current selected-order record, inspect historical uploads and begin an explicit new revision.');context()
    st.info('Uploaded results remain user-supplied history. A checksum is not a signature. No upload can grant a role, configure a key, restore a review decision or approve a mission.')
    current,history=st.tabs(['Download current investigation','Upload and inspect history'])
    with current:
        include=st.checkbox('Include the latest standalone guidance result as separately scoped context',key='_release_include_guidance')
        if st.button('Prepare investigation package'):
            def prepare():
                permission('read');package=make_package(root,board(),oid(),live_guidance=st.session_state.get('_release_guidance_result') if include else None);value=deepcopy(board());value.setdefault('_continuity',{})[oid()]=package['payload']['revision'];store(value);st.session_state['_release_export']=package;st.session_state.pop('_release_report_buffers',None)
            safe(prepare)
        package=st.session_state.get('_release_export');active=package and package['payload']['source']['order_id']==oid() and package['payload']['source']['mode']==mode()
        if active:
            st.caption('Prepared snapshot: '+package['payload']['created_at']+' / revision '+str(package['payload']['revision']['number'])+'. Prepare again after changing findings; downloaded reports are not updated automatically.')
            raw=dump_package(package,root);name='chainshield-'+oid()+'-r'+str(package['payload']['revision']['number']);st.download_button('Download investigation JSON',raw,file_name=name+'.chainshield.json',mime='application/json',on_click='ignore')
            if st.button('Build HTML, PDF and Word reports'):
                def render():permission('read');st.session_state['_release_report_buffers']={'payload_sha256':package['integrity']['payload_sha256'],'files':build_reports(package,root)}
                safe(render)
            reports=st.session_state.get('_release_report_buffers',{})
            if reports.get('payload_sha256')==package['integrity']['payload_sha256']:
                for extension,mime in [('html','text/html'),('pdf','application/pdf'),('docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document')]:st.download_button('Download '+extension.upper()+' report',reports['files'][extension],file_name=name+'.'+extension,mime=mime,on_click='ignore')
            with st.expander('Package integrity and original payload'):st.json(package)
        else:st.caption('Prepare a snapshot for the selected order to enable downloads. Session credentials are never part of this package.')
    with history:
        upload=st.file_uploader('Investigation JSON package',type=['json'],max_upload_size=8,key='_release_upload')
        if st.button('Validate and retain uploaded package',disabled=upload is None):
            def ingest():
                permission('read')
                if upload.size>MAX_BYTES:raise ServiceFault('IMPORT_SIZE','Upload at most 8 MB')
                retain_upload(upload.getvalue(),root)
            safe(ingest)
        items=st.session_state.get('_release_imports',[])
        if items:
            lookup={x['integrity']['payload_sha256']:x for x in items};selected=st.selectbox('Historical package',list(lookup),format_func=lambda key:lookup[key]['payload']['source']['order_id']+' / r'+str(lookup[key]['payload']['revision']['number'])+' / '+key[:10],key='_release_import_pick');package=lookup[selected]
            st.button('Remove selected archive from this session',on_click=remove_import)
            st.warning('UNTRUSTED HISTORICAL RECORD. Source values match this pinned bundle; uploaded prediction/review claims are not authenticated.')
            with st.expander('Inspect unchanged historical payload',expanded=True):st.json(package)
            st.checkbox('Replace the active board for this source mode with a fresh revision; I have downloaded any current work I need',key='_release_continue_confirm')
            identity=permission('read');st.button('Continue as a fresh revision',disabled=not st.session_state.get('_release_continue_confirm') or 'analyze' not in ROLES[identity.role],on_click=resume_import,args=(root,))
        if '_release_import_notice' in st.session_state:st.warning(st.session_state.pop('_release_import_notice'))
        st.caption('JSON packages are the continuation format. PDF/Word/HTML are readable reports, not executable imports. Three historical packages / 12 MB total maximum. Downloads are your responsibility; server restart may remove the session.')

@st.fragment(run_every=60)
def session_watch():
    try:authorize(st.session_state.get(AUTH),trusted_config(),'read')
    except ServiceFault:logout(st.session_state);st.rerun(scope='app')

def main(root):
    st.set_page_config(page_title='ChainShield | Release candidate',page_icon=':material/local_shipping:',layout='wide')
    try:load_release_policy(root)
    except ServiceFault as error:st.error(error.message);st.stop()
    login_gate()
    session_watch()
    try:
        root=Path(root).resolve();identity=permission('read');st.markdown('<style>'+(Path(__file__).parents[1]/'v4/theme.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
        st.sidebar.markdown('## ChainShield');st.sidebar.caption('Authenticated release candidate');st.sidebar.write(identity.account+' / '+identity.role)
        st.sidebar.button('Sign out',on_click=lambda:logout(st.session_state))
        st.sidebar.radio('Data source mode',MODES,key='v4_mode');initialize(root)
        rows=order_picker_rows(board());labels={x['order_id']:x['order_id']+' / '+x['shipping_mode']+' / '+format(float(x['scheduled_shipping_days']),'g')+' days / '+x['destination'] for x in rows};st.sidebar.selectbox('Selected order',list(labels),format_func=labels.get,key='v4_order_'+slug());st.sidebar.caption(str(len(rows))+' source orders / '+str(len({(x['shipping_mode'],float(x['scheduled_shipping_days'])) for x in rows}))+' distinct shipping profiles; one representative of each appears first.');page=st.sidebar.radio('Workspace',PAGES+('Live guidance','Continuity & reports'),key='v4_page')
        st.sidebar.caption('Session-only investigations. Role checks apply on the server. Public hosting acceptance is pending.')
        runtime=get_runtime(str(root));missions=get_missions(str(root))
        permission('read')
        if '_release_continue_notice' in st.session_state:st.success(st.session_state.pop('_release_continue_notice'))
        if page=='Live guidance':live_guidance(root,runtime)
        elif page=='Continuity & reports':continuity_workspace(root)
        else:{'Mission control':mission_control,'Source portfolio':portfolio,'Agent workspace':lambda rt:agent_workspace(rt,missions),'Evidence & provenance':evidence_provenance,'Research & audit':research_audit}[page](runtime)
    except ServiceFault as error:st.error(error.code+': '+error.message)
    except Exception:st.error('RELEASE_UNAVAILABLE: The requested operation could not complete safely; no substitute finding was created.')
