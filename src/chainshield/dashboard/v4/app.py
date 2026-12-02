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
from .catalog import MODES,load_catalog,create_board,analyze_source,provenance_rows,build_request,save_mission,reference_rows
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
        st.subheader('Evidence boundaries');st.write('No automatic shipment-disaster link. No model feature uses recorded outcomes. No label-derived hazard hint. No autonomous external action or paid generation. Every mission has a hash-bound plan and retained trace.')
    rows=portfolio_rows(board());display=[{'Order':x['Order'],'Source date':next(y.get('original_order_date','Not supplied') for y in board()['shipments'] if y['order_id']==x['Order']),'Shipping mode':x['Shipping mode'],'Late-risk estimate':f'{x["Late-risk estimate"]:.1%}' if x['Late-risk estimate'] is not None else 'Not computed','Model state':x['Model state']} for x in rows[:12]];st.dataframe(display,hide_index=True,width='stretch')

def portfolio(runtime):
    view.hero('Source portfolio','Inspect the actual fields and source record before following a model result into an investigation.');context()
    orders,messages,references,compare=st.tabs(['Order records','Dataset messages','Recorded labels vs predictions','Hypothetical input profiles'])
    with orders:
        st.dataframe(provenance_rows(board()),hide_index=True,width='stretch');item=active_order();a,b=st.columns(2);a.write('Preserved source fields');original=deepcopy(item.get('original_values',item))
        if not board()['analyzed']:
            for key in ['label','reference','recorded_outcome']:original.pop(key,None)
        a.json(original);b.write('Prediction input allowlist');b.json({k:item[k] for k in ['order_id','shipping_mode','scheduled_shipping_days']})
        response=board()['shipment_results'].get(oid())
        if response and view.ready(response):view.prediction(response['result'],prefix('source_prediction'))
        st.caption('Source dates/outcomes remain reference context. Customer identifiers, names, addresses, emails, passwords and precise coordinates are not included.')
    with messages:
        rows=signal_rows(board());st.dataframe([{'Signal':x['Signal'],'Dataset':x['Dataset'],'Source event / context':x['Demo region'],'Review':x['Review']} for x in rows],hide_index=True,width='stretch');sid=st.selectbox('Inspect source message',[x['signal_id'] for x in board()['signals']],key='v4_signal_pick_'+slug());item=next(x for x in board()['signals'] if x['signal_id']==sid);st.text(item['text'])
        st.caption('Event metadata is from the dataset, where available; it is not an inferred shipment exposure. Original media links are text only; this application does not fetch images.')
        with st.expander('Source row and annotations'):st.json({'provenance':item.get('provenance',{'origin':'synthetic'}),'annotation_records':item.get('annotation_records',[]) if board()['analyzed'] else 'Available after inference; withheld from model tools'})
        response=board()['signal_results'].get(sid)
        if response:view.incident(response,prefix('source_signal_'+sid))
    with references:
        if not board()['analyzed']:st.info('Analyze this source mode first. Recorded labels are compared after inference.')
        elif mode()!='Dataset replay':st.info('Synthetic examples have no recorded reference outcomes. No match score is fabricated.')
        else:
            rows=reference_rows(board());st.dataframe(rows,hide_index=True,width='stretch')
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
                response=compare_shipping(runtime,{k:active_order()[k] for k in ['order_id','shipping_mode','scheduled_shipping_days']},True);value=deepcopy(board());value['cases'][oid()]['comparison']=response;store(bounded(value))
            safe(run)
        if board()['cases'][oid()]['comparison']:batch_view(board()['cases'][oid()]['comparison'],prefix('profiles'))

def planning_controls():
    case=board()['cases'][oid()];seed=(case.get('planning') or {}).get('request') or {}
    a,b=st.columns(2);budget=a.text_input('Hypothetical budget (INR)',value=seed.get('budget_inr','500.00'),key=prefix('budget'));date=b.text_input('Hypothetical date override (optional)',value=seed.get('overrides',{}).get('scenario_order_date',''),key=prefix('date'))
    labels={'MONITOR':'Monitoring / 0','CARRIER_CONFIRMATION':'Carrier confirmation / 250','EXPEDITED_REVIEW':'Expedited review / 500','ALTERNATIVE_QUOTE':'Alternative quotation / 1000'};actions=st.multiselect('Requested action set (illustrative INR)',list(labels),default=seed.get('requested_actions',['CARRIER_CONFIRMATION','EXPEDITED_REVIEW']),format_func=labels.get,key=prefix('actions'));contacts=st.multiselect('Assumed contacts',['carrier','provider'],default=seed.get('available_contacts',['carrier']),key=prefix('contacts'));approval=st.checkbox('Operations approval is assumed for this scenario',value='operations' in seed.get('approvals',[]),key=prefix('approval'))
    return {'budget':budget,'actions':actions,'contacts':contacts,'operations':approval,'scenario_date':date}

def agent_workspace(runtime,missions):
    view.hero('Agent workspace','Approve a source-bound mission plan, watch real agent steps and connect each conclusion to model/evidence/constraint outputs.');context()
    if not board()['analyzed']:st.info('Analyze this source mode from Mission control before starting an agent mission.');return
    case=board()['cases'][oid()];goal=st.selectbox('Operational objective',MISSIONS,index=MISSIONS.index(case.get('last_mission',MISSIONS[0])),key='v4_goal_'+slug());groups={ds:[x['signal_id'] for x in board()['signals'] if x['dataset']==ds] for ds in ['india_nepal','crisismmd']}
    selected={next(x['dataset'] for x in board()['signals'] if x['signal_id']==sid):sid for sid in case['linked_signals']}
    a,b=st.columns(2);india=a.selectbox('India-Nepal record (optional)',[None]+groups['india_nepal'],index=([None]+groups['india_nepal']).index(selected.get('india_nepal')),format_func=lambda x:x or 'No message selected',key=prefix('mission_india'));crisis=b.selectbox('CrisisMMD record (optional)',[None]+groups['crisismmd'],index=([None]+groups['crisismmd']).index(selected.get('crisismmd')),format_func=lambda x:x or 'No message selected',key=prefix('mission_crisis'))
    st.caption('Associating records is a hypothetical analyst choice; their dates, labels or locations do not establish a real shipment-disaster connection.')
    question=st.text_input('Guidance question',value=case.get('last_question','What carrier checks support road transport planning?'),max_chars=2000,key=prefix('question'));include_plan=st.checkbox('Include hypothetical response assumptions',value=True,key=prefix('include_plan'))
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
                    response=missions.invoke(prepared,prepared['plan_sha256'],references=refs,observer=observe).to_dict();status.update(label='Mission returned: '+response['status'],state='complete' if not response.get('error') else 'error')
                store(save_mission(board(),selected_order,response))
            safe(execute)
    history=board()['mission_records'].get(oid(),[])
    if history:
        response=history[-1]
        if not view.ready(response):
            if response.get('result'):st.dataframe(response['result'].get('agent_trace',[]),hide_index=True)
            return
        value=response['result'];st.subheader('Agent briefing / '+value['status']);st.dataframe(value['briefing'],hide_index=True,width='stretch');brief,tools,comparison,trace=st.tabs(['Next review actions','Backend findings and charts','Recorded-label comparison','Agent trace & provenance'])
        with brief:
            for action in value['next_review_actions']:st.write('- '+action)
            st.caption('The briefing is assembled from validated service facts. Live Luna-written synthesis is not enabled in this stage.')
        with tools:view.workflow(value['execution'],prefix('mission_'+response['request_id']))
        with comparison:
            if value['reference_comparisons']:st.dataframe([{key:(str(item) if key in {'raw_prediction','recorded_label','reference_label'} and item is not None else item) for key,item in row.items()} for row in value['reference_comparisons']],hide_index=True,width='stretch');st.caption('Comparison occurs after inference and does not change predictions, calibration or source annotations.')
            else:st.info('No recorded reference comparison is available for these executed tasks or synthetic records.')
        with trace:st.dataframe(value['agent_trace'],hide_index=True,width='stretch');st.json(value['provenance']);st.json(value['plan']['source_context'])
        st.subheader('Record the human review handover');case=board()['cases'][oid()]
        with st.form(prefix('review_'+case['stage'])):
            target=st.selectbox('Next review state',sorted(TRANSITIONS[case['stage']]),key=prefix('review_target_'+case['stage']));note=st.text_area('Review observation',max_chars=2000,key=prefix('review_note_'+case['stage']));save=st.form_submit_button('Save review observation')
        if save:safe(lambda:store(review_stage(board(),oid(),target,note)))
        for item in board()['cases'][oid()]['notes'][::-1]:st.caption(item['at']+' / user-supplied, not factual certification');st.text(item['text'])

def pin(item):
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

def main(root):
    st.set_page_config(page_title='ChainShield | Source-aware agents v4',page_icon=':material/local_shipping:',layout='wide')
    if not local_review_allowed(sys.argv,st.get_option('server.address')):st.error('Version 4 requires explicit loopback-only local review.');st.stop()
    try:
        root=Path(root).resolve();st.markdown('<style>'+(Path(__file__).parent/'theme.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
        st.sidebar.markdown('## ChainShield');st.sidebar.caption('Source-aware agent workspace / v4');st.sidebar.radio('Data source mode',MODES,key='v4_mode');initialize(root)
        rows=board()['shipments'];labels={x['order_id']:x['order_id']+' / '+x['destination'] for x in rows};st.sidebar.selectbox('Selected order',list(labels),format_func=labels.get,key='v4_order_'+slug());page=st.sidebar.radio('Workspace',PAGES,key='v4_page');st.sidebar.caption('Dataset replay and hypothetical sandbox have isolated session state. Public access, login and live generation remain disabled.')
        st.caption(mode().upper()+' | '+('DEVELOPMENT EXAMPLES / ORIGINAL SOURCE VALUES' if mode()=='Dataset replay' else 'SYNTHETIC INPUTS / NO RECORDED OUTCOMES')+' | BOUNDED AGENTS / NO EXTERNAL ACTIONS')
        runtime=get_runtime(str(root));missions=get_missions(str(root));{'Mission control':mission_control,'Source portfolio':portfolio,'Agent workspace':lambda rt:agent_workspace(rt,missions),'Evidence & provenance':evidence_provenance,'Research & audit':research_audit}[page](runtime)
    except Exception:st.error('V4_UNAVAILABLE: The reviewed source bundle or runtime could not be loaded consistently. No replacement data or finding was fabricated.')
