"""Shipping operations demonstration with selected-order continuity and computed queues."""
from pathlib import Path
from copy import deepcopy
from time import perf_counter
import sys,json,html
import streamlit as st
import plotly.graph_objects as go
from chainshield.services.types import ServiceFault
from ..controller import DashboardRuntime,local_review_allowed,MODEL_NAMES
from ..v2 import presentation as view
from ..v2.analysis import compare_shipping,shipment_batch,incident_batch,SHIPMENT_CSV,INCIDENT_CSV,research_snapshot
from ..v2.app import batch_view
from .operations import load_demo,new_board,analyze_demo,portfolio_rows,signal_rows,shipment_inputs,order,signal,set_links,workflow_request,planning_input,save_workflow,save_plan,review_stage,TRANSITIONS,event,bounded
PAGES=('Operations overview','Shipment desk','Signal desk','Investigation','Response planning','Research & audit','Analysis lab')

@st.cache_resource(show_spinner=False)
def get_runtime(root):return DashboardRuntime(root)
def board():return st.session_state['_cs3_board']
def oid():return st.session_state['v3_order']
def current():return board()['cases'][oid()]
def prefix(name):return 'v3_'+oid()+'_'+name

def initialize(root):
    manifest,sha=load_demo(root)
    if '_cs3_board' not in st.session_state:st.session_state['_cs3_board']=new_board(manifest,sha);st.session_state['v3_order']=manifest['shipments'][0]['order_id']
    if board()['manifest_sha256']!=sha:raise ServiceFault('OPERATIONS_SESSION','Manifest changed; start a new reviewed session')

def navigate(page):st.session_state['v3_page']=page

def inspect_queue_order():
    st.session_state['v3_order']=st.session_state['v3_queue_order'];st.session_state['v3_page']='Shipment desk'

def require_analysis():
    if not board()['analyzed']:st.info('Analyze the demonstration portfolio from Operations overview to compute the saved-model findings.');return False
    return True

def safe_action(fn):
    try:return fn()
    except ServiceFault as error:st.error(error.code+': '+error.message)
    except Exception:st.error('OPERATIONS_ACTION_FAILED: This action could not complete consistently; no substitute finding was created.')
    return None

def run_demo(runtime):
    bar=st.progress(0,text='Preparing saved services')
    value=analyze_demo(runtime,board(),st.session_state['v3_demo_suitability'],lambda stage,done,total:bar.progress(done/total,text=stage+' / '+str(done)+' of '+str(total)))
    st.session_state['_cs3_board']=value;st.success('Portfolio and message findings computed. General guidance retrieved; no verified exposure is inferred.')

def active_context():
    row=order(board(),oid());case=current()
    st.markdown('<div class="cs-context"><b>'+html.escape(row['order_id'])+'</b> &nbsp; '+html.escape(row['customer'])+' &nbsp; | &nbsp; '+html.escape(row['origin']+' -> '+row['destination'])+' &nbsp; | &nbsp; Review stage: '+html.escape(case['stage'])+'</div>',unsafe_allow_html=True)

def display_table(rows,fields):
    values=[]
    for row in rows:
        item={field:row.get(field) for field in fields}
        if 'Late-risk estimate' in item:item['Late-risk estimate']=f'{item["Late-risk estimate"]:.1%}' if item['Late-risk estimate'] is not None else 'Unavailable / not analyzed'
        values.append(item)
    st.dataframe(values,hide_index=True,width='stretch')

def overview(runtime):
    view.hero('Operations overview','Find a shipment to review, inspect signals and carry the same order through investigation and response planning.','CHAINSHIELD V3 / SHIPPING OPERATIONS DEMONSTRATION')
    with st.container(border=True):
        if not board()['analyzed']:
            st.subheader('24 demonstration orders and 8 messages are ready')
            st.caption('Fictitious business context, real saved-model inference. Suitability is a demo declaration; domain fit, events and shipment exposure remain unverified.')
        else:st.caption('Last assessed: '+str(board()['analyzed_at'])+' / current session only. Reanalysis preserves review context but updates computed findings.')
        st.checkbox('Use declared research-model suitability for these synthetic demo inputs',key='v3_demo_suitability')
        if st.button('Analyze demonstration portfolio' if not board()['analyzed'] else 'Reanalyze demonstration portfolio',type='primary',disabled=not st.session_state.get('v3_demo_suitability',False),key='v3_analyze_demo'):safe_action(lambda:run_demo(runtime))
    rows=portfolio_rows(board());signals=signal_rows(board());scored=sum(x['Late-risk estimate'] is not None for x in rows);reviews=sum(x['Model state'] in {'Model review','Failed'} for x in rows)
    view.cards([('Orders scored',str(scored)+' / '+str(len(rows)),'Computed model outputs, not tracking events'),('Model review queue',reviews,'Applicability, confidence and service errors'),('Signals reviewed',str(len(board()['signal_results']))+' / '+str(len(signals)),'Separate text-model outputs'),('Investigations in progress',sum(c['stage'] in {'Investigating','Awaiting information'} for c in board()['cases'].values()),'User-managed review stages')])
    a,b,c=st.columns([2,2,2]);destination=a.selectbox('Destination filter',['All']+sorted({x['Destination'] for x in rows}),key='v3_filter_destination');model_state=b.selectbox('Model queue',['All','Not analyzed','Model review','Failed','Model output available'],key='v3_filter_model');stage=c.selectbox('Investigation stage',['All','New','Investigating','Awaiting information','Reviewed'],key='v3_filter_stage')
    filtered=[x for x in rows if (destination=='All' or x['Destination']==destination) and (model_state=='All' or x['Model state']==model_state) and (stage=='All' or x['Investigation']==stage)]
    st.subheader('Shipment review board');display_table(filtered,['Order','Customer','Destination','Shipping mode','Scheduled days','Late-risk estimate','Model state','Investigation','Reason'])
    if filtered:
        a,b=st.columns([4,1]);a.selectbox('Order to inspect',[x['Order'] for x in filtered],key='v3_queue_order');b.button('Inspect order',on_click=inspect_queue_order,type='primary')
    left,right=st.columns([3,2])
    with left:
        if scored:
            ranked=sorted([x for x in rows if x['Late-risk estimate'] is not None],key=lambda x:x['Late-risk estimate'],reverse=True)[:8]
            fig=go.Figure(go.Bar(x=[x['Late-risk estimate'] for x in ranked][::-1],y=[x['Order'] for x in ranked][::-1],orientation='h',marker_color='#176b87'));fig.update_layout(height=340,title='Higher model estimates in this portfolio',xaxis={'range':[0,1],'tickformat':'.0%','title':'Historical late-risk estimate'},margin={'t':45});st.plotly_chart(fig,key='v3_risk_rank',width='stretch')
            st.caption('Ranking is by the saved model estimate; no operational urgency threshold, incident-based adjustment or guaranteed delay is inferred.')
        else:st.info('The board shows unscored demonstration context until you analyze the portfolio.')
    with right:
        labels=sorted({x['origin'] for x in board()['shipments']})+sorted({x['destination'] for x in board()['shipments']});lanes={}
        for row in board()['shipments']:lanes[(row['origin'],row['destination'])]=lanes.get((row['origin'],row['destination']),0)+1
        fig=go.Figure(go.Sankey(node={'label':labels,'color':['#176b87']*len(labels)},link={'source':[labels.index(x[0]) for x in lanes],'target':[labels.index(x[1]) for x in lanes],'value':list(lanes.values())}));fig.update_layout(height=340,title='Demonstration shipment flows',margin={'t':45});st.plotly_chart(fig,key='v3_lanes',width='stretch');st.caption('Synthetic origin/destination context, not geographic route or live movement tracking.')
    st.subheader('Recent review activity')
    if board()['activity']:st.dataframe(board()['activity'][-8:][::-1],hide_index=True,width='stretch')
    else:st.caption('No analysis or review action has been taken yet. The portfolio counts above come from the labelled demonstration manifest.')

def shipment_desk(runtime):
    row=order(board(),oid());view.hero('Shipment desk','One selected order, its model evidence and its investigation context.');active_context()
    a,b=st.columns([3,2])
    with a:
        display_table([{'Field':k.replace('_',' ').capitalize(),'Value':str(v)} for k,v in row.items() if k not in {'context_origin','recorded_outcome'}],['Field','Value'])
    with b:
        st.subheader('Next actions');st.button('Open investigation',on_click=navigate,args=('Investigation',),type='primary');st.button('Inspect signal queue',on_click=navigate,args=('Signal desk',));st.button('Evaluate response options',on_click=navigate,args=('Response planning',));st.caption('Only shipping mode and scheduled days are model features. Customer, cargo, lane and movement stage are synthetic display context.')
    if not require_analysis():return
    response=board()['shipment_results'].get(oid())
    if not view.ready(response):return
    value=response['result'];risk=value.get('details',{}).get('late_risk_probability');view.cards([('Historical late-risk estimate',f'{risk:.1%}' if risk is not None else 'Unavailable','No disruption-based adjustment'),('Model review','Required' if response['status']!='ok' else 'Output available',', '.join(value.get('reason_codes',[])) or 'Research review remains necessary'),('Signal associations',len(current()['linked_signals']),current()['association']+' / not verified exposure')])
    with st.expander('Model probabilities, drivers and provenance'):view.prediction(value,prefix('shipment_evidence'))
    st.subheader('Shipping-input profile comparison');st.caption('Four supported mode/day combinations; this is not a recommended service switch or causal benefit estimate.')
    if st.button('Compare supported shipping profiles',key=prefix('compare')):
        def compare():
            result=compare_shipping(runtime,shipment_inputs(row),board()['declared_suitability']);value=deepcopy(board());value['cases'][oid()]['comparison']=result;event(value,'Shipping profiles compared',oid(),'Two model fields varied; no benefit or new outcome estimated');st.session_state['_cs3_board']=bounded(value)
        safe_action(compare)
    if current()['comparison']:batch_view(current()['comparison'],prefix('comparison_view'))

def signal_desk(runtime):
    view.hero('Signal desk','Screen and inspect messages, then explicitly attach an unverified hypothesis to the selected order.');active_context()
    rows=signal_rows(board());a,b=st.columns(2);dataset=a.selectbox('Signal dataset',['All','india_nepal','crisismmd'],key='v3_signal_dataset');status=b.selectbox('Signal review queue',['All','Not analyzed','Review required','Failed','Model output available'],key='v3_signal_status');text=st.text_input('Find message text',key='v3_signal_search')
    filtered=[x for x in rows if (dataset=='All' or x['Dataset']==dataset) and (status=='All' or x['Review']==status) and (not text or text.casefold() in x['Message'].casefold())]
    display_table(filtered,['Signal','Dataset','Demo region','Screening suggestion','Humanitarian suggestion','Review'])
    if not filtered:st.info('No messages match these view filters.');return
    selected=st.selectbox('Signal to inspect',[x['Signal'] for x in filtered],key='v3_signal_pick');item=signal(board(),selected);st.text(item['text']);st.caption('Region is fictitious display context. No date/place matching or classifier output verifies an event or shipment exposure.')
    if not require_analysis():return
    response=board()['signal_results'].get(selected)
    with st.expander('Task findings, confidence and model drivers',expanded=True):view.incident(response,'v3_signal_'+selected)
    existing=[sid for sid in current()['linked_signals'] if signal(board(),sid)['dataset']==item['dataset'] and sid!=selected]
    if existing:st.info('Attaching this message replaces '+existing[0]+' for the same dataset in the selected investigation.')
    if st.button(('Replace same-dataset hypothesis' if existing else 'Attach hypothetical signal')+' / '+oid(),key='v3_attach_signal'):
        def attach():
            ids=[sid for sid in current()['linked_signals'] if signal(board(),sid)['dataset']!=item['dataset']]+[selected];st.session_state['_cs3_board']=set_links(board(),oid(),ids,'hypothetical');st.success('Investigation context updated. Shipment model estimates remain unchanged.')
        safe_action(attach)
    st.button('Continue to investigation',on_click=navigate,args=('Investigation',),type='primary')

def plan_controls(key):
    key=key+'_revision_'+str(current()['planning_revision'])
    saved=current()['planning'];seed=saved['request'] if saved else {'budget_inr':'500.00','requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'available_contacts':['carrier'],'approvals':[],'overrides':{}}
    labels={'MONITOR':'Monitor / INR 0','CARRIER_CONFIRMATION':'Carrier confirmation / INR 250','EXPEDITED_REVIEW':'Expedited review / INR 500','ALTERNATIVE_QUOTE':'Alternative quotation / INR 1,000'}
    a,b=st.columns([1,2]);budget=a.text_input('Scenario budget (INR)',value=seed['budget_inr'],key=key+'_budget');actions=b.multiselect('Requested action set',list(labels),default=seed['requested_actions'],format_func=labels.get,key=key+'_actions')
    a,b=st.columns(2);contacts=a.multiselect('Available contacts (assumed)',['carrier','provider'],default=seed['available_contacts'],key=key+'_contacts');operations=b.checkbox('Operations approval is assumed',value='operations' in seed['approvals'],key=key+'_approval');scenario_date=st.text_input('Hypothetical date override (optional YYYY-MM-DD)',value=seed.get('overrides',{}).get('scenario_order_date',''),key=key+'_date')
    return {'budget':budget,'actions':actions,'contacts':contacts,'operations':operations,'scenario_date':scenario_date}

def investigation(runtime):
    view.hero('Investigation desk','Carry the selected order and chosen signal hypotheses into evidence retrieval, numeric checks and constrained planning.');active_context()
    if not require_analysis():return
    case=current();rev=str(case['context_revision']);groups={dataset:[x['signal_id'] for x in board()['signals'] if x['dataset']==dataset] for dataset in ['india_nepal','crisismmd']}
    linked={signal(board(),sid)['dataset']:sid for sid in case['linked_signals']}
    with st.form(prefix('context_form_'+rev)):
        a,b=st.columns(2);india=a.selectbox('India-Nepal hypothesis',[None]+groups['india_nepal'],index=([None]+groups['india_nepal']).index(linked.get('india_nepal')),format_func=lambda x:x or 'No signal selected',key=prefix('ctx_india_'+rev));crisis=b.selectbox('CrisisMMD hypothesis',[None]+groups['crisismmd'],index=([None]+groups['crisismmd']).index(linked.get('crisismmd')),format_func=lambda x:x or 'No signal selected',key=prefix('ctx_crisis_'+rev));association=st.selectbox('Association declaration',['hypothetical','user_supplied'],index=1 if case['association']=='user_supplied' else 0,key=prefix('ctx_association_'+rev));save=st.form_submit_button('Save investigation context')
    if save:
        def update():st.session_state['_cs3_board']=set_links(board(),oid(),[x for x in [india,crisis] if x],association);st.success('Context saved; it does not verify exposure or change portfolio predictions.')
        safe_action(update)
    st.caption('Current saved hypotheses: '+(', '.join(current()['linked_signals']) or 'None')+' / '+current()['association']+'. Workflow uses the saved selection above.')
    with st.form(prefix('workflow_form')):
        question=st.text_input('Operational guidance question',value='What carrier checks support road transport planning?',max_chars=2000,key=prefix('question'));include_plan=st.checkbox('Include hypothetical response constraints',value=True,key=prefix('include_plan'))
        with st.expander('Planning assumptions (used only when included)'):controls=plan_controls(prefix('wf_plan'))
        run=st.form_submit_button('Run selected-order investigation',type='primary')
    if run:
        selected_order=oid()
        def execute():
            plan=planning_input(board(),selected_order,**controls) if include_plan else None;request=workflow_request(board(),selected_order,question,plan);start=perf_counter()
            with st.spinner('Intelligence -> knowledge -> planning -> report validation'):response=runtime.combined(request)
            st.session_state['_cs3_board']=save_workflow(board(),selected_order,request,response,perf_counter()-start)
        safe_action(execute)
    history=current()['history']
    if history:
        latest=history[-1];st.caption('Last computation: '+latest['at']+' / '+f'{latest["seconds"]:.2f}'+' seconds');view.workflow(latest['response'],prefix('workflow_'+latest['id']))
    else:
        general=board()['general_guidance'];st.subheader('General guidance already retrieved for this portfolio')
        st.caption('This is general assessment guidance, not a selected-order investigation result.')
        if view.ready(general):view.evidence_items(general['result'].get('evidence',[])[:2],prefix('general_guidance'))
    st.button('Continue to response planning',on_click=navigate,args=('Response planning',))

def response_planning(runtime):
    view.hero('Response planning and handover','Check hypothetical options, capture unresolved questions and move the review forward without executing actions.');active_context()
    if not require_analysis():return
    with st.form(prefix('response_plan_form')):
        controls=plan_controls(prefix('standalone_plan'));run=st.form_submit_button('Evaluate selected-order response',type='primary')
    if run:
        selected_order=oid()
        def compute():
            request=planning_input(board(),selected_order,**controls);response=runtime.scenario(request);st.session_state['_cs3_board']=save_plan(board(),selected_order,request,response)
        safe_action(compute)
    if current()['planning']:
        st.caption('Last computed plan: '+current()['planning'].get('at','previous computation'))
        with st.expander('Inputs for this planning result'):st.json(current()['planning']['request'])
        view.scenario(current()['planning']['response'],prefix('response_plan_view'))
    st.subheader('Review handover');stage=current()['stage'];st.caption('Current stage: '+stage+'. This is an unauthenticated user workflow annotation, not an approval or factual certification.')
    with st.form(prefix('review_form_'+stage)):
        target=st.selectbox('Next review stage',sorted(TRANSITIONS[stage]),key=prefix('review_target_'+stage));note=st.text_area('Observation / unresolved question',max_chars=2000,key=prefix('review_note_'+stage));save=st.form_submit_button('Record review handover')
    if save:
        def record():st.session_state['_cs3_board']=review_stage(board(),oid(),target,note);st.session_state['_v3_notice']='Review observation recorded. Model outputs and exposure verification remain unchanged.';st.rerun()
        safe_action(record)
    for item in current()['notes'][::-1]:
        with st.container(border=True):st.caption(item['at']+' / '+item['stage']+' / user-supplied');st.text(item['text'])

def research_audit(runtime):
    view.hero('Research and audit','Inspect the recorded model evidence and trace each investigation without treating workflow stages as semantic or operational approval.')
    data=research_snapshot(runtime);st.dataframe(data['overview']['metrics'],hide_index=True,width='stretch')
    fig=go.Figure(go.Bar(y=[x['Dataset / task'] for x in data['overview']['metrics']],x=[x['Final macro-F1'] for x in data['overview']['metrics']],orientation='h',marker_color='#176b87'));fig.update_layout(height=360,xaxis={'range':[0,1],'title':'Saved final-test macro-F1'},margin={'t':10});st.plotly_chart(fig,key='v3_research_macro',width='stretch');st.caption('Different tasks/cohorts are not directly comparable. Shipment inference has only two model features; repeated input profiles share estimates. CrisisMMD humanitarian performance and source applicability remain limitations.')
    active_context();case=current();st.dataframe([{'Computed':x['at'],'Request':x['id'],'State':x['response'].get('status'),'Seconds':round(x['seconds'],3)} for x in case['history']],hide_index=True,width='stretch')
    if case['history']:
        selected=st.selectbox('Retained investigation',[x['id'] for x in case['history']][::-1],key=prefix('audit_record'));record=next(x for x in case['history'] if x['id']==selected)
        with st.expander('Original request, trace, numerical snapshots and provenance'):st.json(record)
    with st.expander('Session activity log'):st.dataframe(board()['activity'][::-1],hide_index=True,width='stretch')
    with st.expander('Freeze and review policy'):st.json(data['overview'])
    st.caption('Login, live written guidance, structured investigation exports/imports and public deployment remain pending. This local workspace does not execute operational actions.')

def analysis_lab(runtime):
    view.hero('Analysis lab','Run a bounded independent CSV batch without replacing the portfolio or manufacturing shipment-to-event links.')
    kind=st.selectbox('Batch type',['Shipment orders','Incident messages'],key='v3_lab_kind');is_incident=kind=='Incident messages';template=INCIDENT_CSV if is_incident else SHIPMENT_CSV
    st.download_button('Download synthetic CSV template',template,file_name='chainshield_demo.csv',mime='text/csv',key='v3_lab_template')
    raw=st.text_area('Paste UTF-8 CSV',value=template,height=160,key='v3_lab_csv_'+kind);upload=st.file_uploader('Or upload the matching CSV template',type=['csv'],max_upload_size=1,key='v3_lab_upload_'+kind)
    if upload is not None:
        if upload.size>200000:st.error('Maximum 200,000 CSV bytes.');return
        raw=upload.getvalue()
    with st.form('v3_lab_form'):
        eligible=st.checkbox('I confirm suitability for these research-model inputs',key='v3_lab_eligible');type_eligible=st.checkbox('Flood/earthquake type applicability is declared for India-Nepal rows',key='v3_lab_type',disabled=not is_incident);run=st.form_submit_button('Analyze independent batch')
    if run:
        def execute():
            try:response=incident_batch(runtime,raw,eligible,type_eligible) if is_incident else shipment_batch(runtime,raw,eligible)
            except ServiceFault as error:response={'status':'invalid_input','error':{'code':error.code,'message':error.message},'result':None}
            value=deepcopy(board());value['lab_results'][kind]=response;event(value,'Independent batch analyzed',None,kind+'; not merged with portfolio');st.session_state['_cs3_board']=bounded(value)
        safe_action(execute)
    if kind in board()['lab_results']:batch_view(board()['lab_results'][kind],'v3_lab_'+kind,incident=is_incident)

def main(root):
    st.set_page_config(page_title='ChainShield | Operations v3',page_icon=':material/local_shipping:',layout='wide')
    if not local_review_allowed(sys.argv,st.get_option('server.address')):st.error('Version 3 requires explicit loopback-only local review. Public/authenticated access is not enabled.');st.stop()
    try:
        root=Path(root).resolve();initialize(root);st.markdown('<style>'+(Path(__file__).parent/'theme.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
        st.sidebar.markdown('## ChainShield');st.sidebar.caption('Operations command centre / v3')
        options=[x['order_id'] for x in board()['shipments']];labels={x['order_id']:x['order_id']+' / '+x['destination'] for x in board()['shipments']};st.sidebar.selectbox('Selected shipment',options,format_func=labels.get,key='v3_order')
        page=st.sidebar.radio('Workspace',PAGES,key='v3_page');notice=st.session_state.pop('_v3_notice',None)
        if notice:st.success(notice)
        st.sidebar.caption('Selected shipment carries across the operational screens. Synthetic business context; source data and model estimates remain separate.')
        st.caption('DEMONSTRATION PORTFOLIO  |  LOCAL REVIEW  |  NO LIVE TRACKING OR GENERATION  |  EXPOSURE UNVERIFIED')
        runtime=get_runtime(str(root));{'Operations overview':overview,'Shipment desk':shipment_desk,'Signal desk':signal_desk,'Investigation':investigation,'Response planning':response_planning,'Research & audit':research_audit,'Analysis lab':analysis_lab}[page](runtime)
    except Exception:st.error('OPERATIONS_UNAVAILABLE: Reviewed configuration or local assets could not be loaded consistently. No substitute result was created.')
