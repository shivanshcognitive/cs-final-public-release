"""Enriched local-review workspace; no providers, external assets or persistence."""
from pathlib import Path
from time import perf_counter
import sys,json,hashlib
import streamlit as st
import plotly.graph_objects as go
from chainshield.services.types import ServiceFault
from ..controller import DashboardRuntime,local_review_allowed,scenario_request,MODEL_NAMES
from .analysis import SHIPMENT_CSV,INCIDENT_CSV,SCHEDULES,shipment_batch,incident_batch,compare_shipping,queue_summary,research_snapshot
from .state import PRESETS,new_book,create_case,record_result,bookmark,add_note,delete_case,latest,review_count
from . import presentation as view
PAGES=('Command centre','Shipment lab','Incident desk','Evidence explorer','Planning studio','Case workspace','Research scorecard')
EXPECTED={'schema_version':2,'stage':'local_review','public_access_enabled':False,'generation_enabled':False,'max_shipment_rows':50,'max_incident_rows':20,'max_csv_bytes':200000,'max_cases':6,'max_records_per_case':8,'max_bookmarks_per_case':20,'max_case_characters':2000000}

@st.cache_resource(show_spinner=False)
def get_runtime(root):return DashboardRuntime(root)
def _book():return st.session_state['_cs2_casebook']
def _id():return st.session_state['v2_active_case']
def _case():return _book()['cases'][_id()]
def _prefix(name):return 'v2_'+_id()+'_'+name

def ensure_book():
    if '_cs2_casebook' not in st.session_state:
        book,identifier=create_case(new_book(),'Flood relief readiness','Flood relief readiness')
        st.session_state['_cs2_casebook']=book;st.session_state['v2_active_case']=identifier

def change_page(page):st.session_state['v2_page']=page

def new_case_callback():
    try:
        book,identifier=create_case(_book(),st.session_state['v2_new_title'],st.session_state['v2_new_preset'])
        st.session_state['_cs2_casebook']=book;st.session_state['v2_active_case']=identifier
        st.session_state['_v2_notice']='Created a new synthetic demonstration case.'
    except ServiceFault as error:st.session_state['_v2_notice']=error.message

def remove_case_callback():
    try:
        book,identifier=delete_case(_book(),_id());st.session_state['_cs2_casebook']=book;st.session_state['v2_active_case']=identifier
        st.session_state['_v2_notice']='Removed the case from this session.'
    except ServiceFault as error:st.session_state['_v2_notice']=error.message

def clear_case_callback():
    book=dict(_book());book['cases']=dict(book['cases']);case=dict(book['cases'][_id()]);case.update(records=[],bookmarks=[],notes=[],events=[]);book['cases'][_id()]=case;st.session_state['_cs2_casebook']=book

def perform(kind,inputs,fn):
    start=perf_counter()
    try:
        with st.spinner('Running the verified local services...'):response=fn()
    except ServiceFault as error:response={'service':kind,'status':'invalid_input' if error.code.startswith('INPUT_') else 'error','result':None,'error':{'code':error.code,'message':error.message}}
    except Exception:response={'service':kind,'status':'error','result':None,'error':{'code':'DASHBOARD_ACTION_FAILED','message':'Analysis could not complete; no substitute result was created.'}}
    try:
        book,_=record_result(_book(),_id(),kind,inputs,response,perf_counter()-start);st.session_state['_cs2_casebook']=book
    except ServiceFault as error:st.error('Result was not added to the session case: '+error.message)

def result_for(kind):
    record=latest(_case(),kind)
    if record:
        st.caption('Submitted '+record['created_at']+' | '+f'{record["seconds"]:.2f}'+' seconds | '+record['id'])
        with st.expander('Submitted inputs and provenance'):st.json(record['inputs'])
    return record

def shipment_input(prefix):
    a,b,c=st.columns([2,2,1]);reference=a.text_input('Order reference',value='SYNTHETIC-ORDER',key=prefix+'_order');mode=b.selectbox('Shipping service',list(SCHEDULES),key=prefix+'_mode');days=c.number_input('Scheduled days',min_value=0.0,max_value=365.0,value=1.0,step=1.0,key=prefix+'_days')
    eligible=st.checkbox('I confirm suitability for the DataCo research model',key=prefix+'_eligible')
    return {'order_id':reference,'shipping_mode':mode,'scheduled_shipping_days':days},eligible

def incident_input(prefix,dataset,text,hazard=None):
    value={'dataset':dataset,'text':st.text_area('Message',value=text,max_chars=20000,key=prefix+'_text'),'domain_eligible':st.checkbox('I confirm suitability for this dataset model',key=prefix+'_eligible'),'type_eligible':False}
    if dataset=='india_nepal':
        a,b=st.columns(2);value['type_eligible']=a.checkbox('Flood/earthquake task is applicable',key=prefix+'_type')
        options=['Unknown','flood','earthquake','hurricane','wildfire'];hint=b.selectbox('Declared hazard',options,index=options.index(hazard) if hazard in options else 0,key=prefix+'_hazard');value['disaster_type_hint']=None if hint=='Unknown' else hint
    return value

def scenario_input(prefix,seed):
    labels={'MONITOR':'Monitoring / INR 0','CARRIER_CONFIRMATION':'Carrier confirmation / INR 250','EXPEDITED_REVIEW':'Expedited review / INR 500','ALTERNATIVE_QUOTE':'Alternative quotation / INR 1,000'}
    a,b=st.columns([1,2]);budget=a.text_input('Hypothetical budget (INR)',value=seed['budget'],key=prefix+'_budget');actions=b.multiselect('Requested actions',list(labels),default=seed['actions'],format_func=labels.get,key=prefix+'_actions')
    a,b=st.columns(2);contacts=a.multiselect('Available contacts (assumed)',['carrier','provider'],default=['carrier'],key=prefix+'_contacts');operations=b.checkbox('Operations approval is assumed',key=prefix+'_operations')
    with st.expander('Original record and hypothetical overrides'):
        a,b=st.columns(2);order=a.text_input('Original order reference',value='SYNTHETIC-ORDER',key=prefix+'_order');original_date=a.text_input('Original recorded date',value='2016-01-01',key=prefix+'_original_date');outcome=a.selectbox('Original late outcome',['Unknown','0','1'],key=prefix+'_outcome');scenario_date=b.text_input('Hypothetical date override',value='',key=prefix+'_scenario_date');exposure=b.selectbox('Exposure declaration',['unknown','user_supplied','hypothetical'],key=prefix+'_exposure')
    return scenario_request(budget=budget,actions=actions,contacts=contacts,operations=operations,order_id=order,original_date=original_date,original_outcome=outcome,scenario_date=scenario_date,exposure=exposure)

def csv_input(prefix,kind):
    template=SHIPMENT_CSV if kind=='shipment' else INCIDENT_CSV
    st.caption('Use the synthetic template or your own data. Uploaded CSV takes precedence over pasted text. Maximum 200,000 bytes; '+('50 orders.' if kind=='shipment' else '20 messages.'))
    st.download_button('Download CSV template',data=template,file_name='chainshield_'+kind+'_template.csv',mime='text/csv',key=prefix+'_template')
    upload=st.file_uploader('Optional CSV file',type=['csv'],max_upload_size=1,key=prefix+'_upload')
    raw=st.text_area('Or paste CSV',value=template,height=140,key=prefix+'_csv')
    if upload is not None:
        if upload.size>200000:st.error('CSV exceeds 200,000 bytes.');return None
        return upload.getvalue()
    return raw

def batch_view(response,key,incident=False):
    if not view.ready(response):return
    summary=queue_summary(response);counts={label:sum(x['Queue']==label for x in summary) for label in ['Review required','Failed','Accepted model output']}
    view.cards([('Rows analyzed',len(summary),'Bounded service calls'),('Need review',counts['Review required'],'No row is suppressed'),('Failed rows',counts['Failed'],'Input/task errors retained'),('Accepted model outputs',counts['Accepted model output'],'Still unverified observations')])
    queue=st.selectbox('Queue filter',['All','Review required','Failed','Accepted model output'],key=key+'_filter');visible=[x for x in summary if queue=='All' or x['Queue']==queue];st.dataframe(visible,hide_index=True,width='stretch')
    if not incident:
        valid=[x for x in summary if x['Late-risk estimate'] is not None]
        if valid:
            fig=go.Figure(go.Bar(x=[x['Reference'] for x in valid],y=[x['Late-risk estimate'] for x in valid],marker_color='#176b87'));fig.update_layout(yaxis={'range':[0,1],'tickformat':'.0%','title':'Historical late-risk estimate'},height=290,margin={'t':10});st.plotly_chart(fig,key=key+'_risk',width='stretch')
    if visible:
        selected=st.selectbox('Inspect a row',[x['Reference'] for x in visible],key=key+'_row');row=next(x for x in response['result']['rows'] if x['reference']==selected)
        if incident:view.incident(row['response'],key+'_selected_'+selected)
        elif view.ready(row['response']):view.prediction(row['response']['result'],key+'_selected_'+selected)
        with st.expander('Exact row inputs'):st.json(row['inputs'])

def command_centre(runtime):
    case=_case();view.hero('Your logistics review desk','Independent model findings, cited evidence and hypothetical decisions in one case. Start with a demonstration or work through a targeted analysis.')
    view.cards([('Active case',case['title'],'Synthetic demonstration context'),('Completed analyses',len(case['records']),'Current case; actual submissions only'),('Awaiting research review',review_count(case),'Not operational emergency alerts'),('Bookmarked excerpts',len(case['bookmarks']),'Saved in this session only')])
    left,right=st.columns([3,2])
    with left:
        st.subheader('Start a guided demonstration')
        with st.form('v2_new_case_form'):
            st.text_input('Case title',value='New logistics investigation',max_chars=100,key='v2_new_title');preset=st.selectbox('Demonstration',list(PRESETS),key='v2_new_preset');st.caption(PRESETS[preset]['description']);st.form_submit_button('Create case',on_click=new_case_callback)
        st.subheader('Choose your next action')
        a,b,c=st.columns(3);a.button('Review shipments',on_click=change_page,args=('Shipment lab',));b.button('Triage messages',on_click=change_page,args=('Incident desk',));c.button('Run investigation',on_click=change_page,args=('Case workspace',))
    with right:
        st.subheader('Case activity')
        if case['events']:st.dataframe(case['events'][-8:][::-1],hide_index=True,width='stretch')
        else:st.info('No case activity yet.')
        st.info(PRESETS[case['preset']]['description'])
        st.caption('No live event feed, verified exposure, carrier-price lookup or action execution is implied.')
    if case['records']:
        st.subheader('Observed analysis runtimes')
        fig=go.Figure(go.Bar(x=[x['kind']+' / '+x['id'][:4] for x in case['records']],y=[x['seconds'] for x in case['records']],marker_color='#176b87'));fig.update_layout(height=260,yaxis_title='Measured local seconds',margin={'t':10});st.plotly_chart(fig,key=_prefix('runtime'),width='stretch')

def shipment_lab(runtime):
    view.hero('Shipment lab','Inspect an order, compare supported feature combinations, or review a bounded order batch. Estimates remain historical delivery risk.')
    single,compare,batch=st.tabs(['Single order','Shipping-option comparison','Batch review'])
    with single:
        with st.form(_prefix('ship_form')):
            record,eligible=shipment_input(_prefix('ship'));run=st.form_submit_button('Analyze order')
        if run:perform('shipment',{'record':record,'domain_eligible':eligible},lambda:runtime.shipment(record,eligible))
        item=result_for('shipment')
        if item and view.ready(item['response']):view.prediction(item['response']['result'],'v2_ship_'+item['id'])
    with compare:
        st.info('Each option changes BOTH shipping mode and scheduled days to a recorded-support combination. These are hypothetical model inputs, not causal service-switch benefits or a carrier recommendation.')
        with st.form(_prefix('compare_form')):
            ref=st.text_input('Comparison order reference',value='SYNTHETIC-COMPARE',key=_prefix('compare_ref'));eligible=st.checkbox('I confirm DataCo model suitability for this comparison',key=_prefix('compare_eligible'));run=st.form_submit_button('Compare shipping options')
        if run:perform('comparison',{'order_id':ref,'domain_eligible':eligible},lambda:compare_shipping(runtime,{'order_id':ref},eligible))
        item=result_for('comparison')
        if item:batch_view(item['response'],'v2_compare_'+item['id'])
    with batch:
        raw=csv_input(_prefix('ship_batch'),'shipment')
        with st.form(_prefix('ship_batch_form')):
            eligible=st.checkbox('I confirm suitability of all rows for the DataCo model',key=_prefix('ship_batch_eligible'));run=st.form_submit_button('Validate and analyze orders',disabled=raw is None)
        if run:perform('shipment_batch',{'csv_sha256':hashlib.sha256(raw.encode() if isinstance(raw,str) else raw).hexdigest(),'domain_eligible':eligible},lambda:shipment_batch(runtime,raw,eligible))
        item=result_for('shipment_batch')
        if item:batch_view(item['response'],'v2_ship_batch_'+item['id'])

def incident_desk(runtime):
    view.hero('Incident desk','Separate dataset taxonomies, message-level review and retained task outputs. Screening never establishes event authenticity.')
    single,batch=st.tabs(['Single message','Message review queue']);seed=PRESETS[_case()['preset']]
    with single:
        dataset=st.selectbox('Dataset',['india_nepal','crisismmd'],format_func=lambda x:'India-Nepal' if x=='india_nepal' else 'CrisisMMD / text only',key=_prefix('incident_dataset'))
        with st.form(_prefix('incident_form_'+dataset)):
            text=seed.get('india' if dataset=='india_nepal' else 'crisis') or 'Families need water, food and shelter after the flood.';value=incident_input(_prefix('incident_'+dataset),dataset,text,seed.get('hazard'));run=st.form_submit_button('Analyze message')
        if run:perform('incident_'+dataset,value,lambda:runtime.incident(**value))
        item=result_for('incident_'+dataset)
        if item:view.incident(item['response'],'v2_inc_'+item['id'])
    with batch:
        raw=csv_input(_prefix('incident_batch'),'incident')
        with st.form(_prefix('incident_batch_form')):
            eligible=st.checkbox('I confirm dataset suitability for all messages',key=_prefix('incident_batch_eligible'));type_eligible=st.checkbox('The flood/earthquake task is applicable to India-Nepal rows',key=_prefix('incident_batch_type'));run=st.form_submit_button('Validate and triage messages',disabled=raw is None)
        if run:perform('incident_batch',{'csv_sha256':hashlib.sha256(raw.encode() if isinstance(raw,str) else raw).hexdigest(),'domain_eligible':eligible,'type_eligible':type_eligible},lambda:incident_batch(runtime,raw,eligible,type_eligible))
        item=result_for('incident_batch')
        if item:batch_view(item['response'],'v2_inc_batch_'+item['id'],incident=True)

def bookmark_evidence(item):
    try:st.session_state['_cs2_casebook']=bookmark(_book(),_id(),item);st.success('Excerpt bookmarked for this case.');st.rerun()
    except ServiceFault as error:st.error(error.message)

def evidence_explorer(runtime):
    view.hero('Evidence explorer','Inspect the exact retrieved passages, context and source records; bookmark useful excerpts for your case.')
    search,saved=st.tabs(['Search & inspect','Case bookmarks']);seed=PRESETS[_case()['preset']]
    with search:
        with st.form(_prefix('evidence_form')):
            question=st.text_input('Guidance question',value=seed.get('question') or 'What should a logistics assessment investigate?',max_chars=2000,key=_prefix('evidence_question'));scope=st.selectbox('Source collection',['operational_guidance','project_policy','mixed','auto'],format_func=lambda x:{'operational_guidance':'Public operational guidance','project_policy':'Project policies / design notes','mixed':'Mixed collection','auto':'Automatic scope'}[x],key=_prefix('evidence_scope'));run=st.form_submit_button('Retrieve evidence')
        if run:perform('knowledge',{'question':question,'source_scope':scope},lambda:runtime.knowledge(question,scope))
        item=result_for('knowledge')
        if item and view.ready(item['response']):
            value=item['response']['result'];items=value.get('evidence',[]);view.cards([('Retrieved excerpts',len(items),'Top ranked for the submitted question'),('Source records / chapters',len({x['document_id'] for x in items}),'Not a count of independent publications'),('Bookmarked',len(_case()['bookmarks']),'Current case only')]);term=st.text_input('Find within these excerpts',key=_prefix('evidence_filter'));kind=st.selectbox('Excerpt type',['All','Public guidance','Project design'],key=_prefix('evidence_kind'))
            filtered=[x for x in items if (not term or term.casefold() in (x.get('text','')+' '+x.get('context_prefix','')).casefold()) and (kind=='All' or kind=='Project design' and x.get('planned_design') or kind=='Public guidance' and not x.get('planned_design'))]
            if filtered:view.evidence_items(filtered,'v2_evidence_'+item['id'],bookmark_evidence)
            else:st.info('No excerpts match this view filter; the underlying retrieval is unchanged.')
            with st.expander('Retrieval provenance'):st.json(value.get('provenance',{}))
    with saved:
        if _case()['bookmarks']:view.evidence_items(_case()['bookmarks'],_prefix('saved_evidence'))
        else:st.info('Bookmark a retrieved excerpt to keep it with this session case.')

def planning_studio(runtime):
    view.hero('Planning studio','Explore illustrative action costs and prerequisites, preserving original records and hypothetical overrides separately.')
    with st.form(_prefix('planning_form')):
        value=scenario_input(_prefix('plan'),PRESETS[_case()['preset']]);run=st.form_submit_button('Evaluate action set')
    if run:perform('scenario',value,lambda:runtime.scenario(value))
    item=result_for('scenario')
    if item:view.scenario(item['response'],'v2_plan_'+item['id'])

def case_workspace(runtime):
    seed=PRESETS[_case()['preset']];view.hero(_case()['title'],seed['description'],'CHAINSHIELD / ACTIVE SYNTHETIC CASE')
    build,history,notes=st.tabs(['Run integrated investigation','Findings & case history','Review notes'])
    with build:
        a,b,c,d=st.columns(4);ship=a.checkbox('DataCo shipment',value=seed['shipment'],key=_prefix('use_ship'));india=b.checkbox('India-Nepal',value=bool(seed.get('india')),key=_prefix('use_india'));crisis=c.checkbox('CrisisMMD text',value=bool(seed.get('crisis')),key=_prefix('use_crisis'));plan=d.checkbox('Hypothetical plan',value=True,key=_prefix('use_plan'))
        with st.form(_prefix('workflow_form')):
            question=st.text_input('Guidance question (optional)',value=seed.get('question') or '',max_chars=2000,key=_prefix('workflow_question'));request={'question':question if question.strip() else None,'incidents':[],'generate':False}
            if ship:
                with st.expander('Shipment inputs',expanded=True):record,eligible=shipment_input(_prefix('wf_ship'));request['shipment']={'record':record,'domain_eligible':eligible}
            if india:
                with st.expander('India-Nepal message',expanded=True):request['incidents'].append(incident_input(_prefix('wf_india'),'india_nepal',seed.get('india') or 'Flood rescue volunteers need drinking water.',seed.get('hazard')))
            if crisis:
                with st.expander('CrisisMMD message',expanded=True):request['incidents'].append(incident_input(_prefix('wf_crisis'),'crisismmd',seed.get('crisis') or 'Earthquake survivors need shelter.'))
            if plan:
                with st.expander('Illustrative planning assumptions',expanded=False):request['scenario']=scenario_input(_prefix('wf_plan'),seed)
            run=st.form_submit_button('Run case investigation')
        if run:perform('workflow',request,lambda:runtime.combined(request))
        item=result_for('workflow')
        if item:view.workflow(item['response'],'v2_workflow_'+item['id'])
    with history:
        case=_case();st.caption('Retained analyses belong to this case. Notes and bookmarks do not revise their original model responses.')
        if case['records']:
            st.dataframe([{'Recorded':x['created_at'],'Analysis':x['kind'],'State':x['response'].get('status'),'Seconds':round(x['seconds'],3),'Record':x['id']} for x in case['records']][::-1],hide_index=True,width='stretch')
            selected=st.selectbox('Inspect retained record',[x['id'] for x in case['records']][::-1],format_func=lambda ident:next(x['kind']+' / '+x['created_at'] for x in case['records'] if x['id']==ident),key=_prefix('history_record'));row=next(x for x in case['records'] if x['id']==selected)
            with st.expander('Submitted inputs'):st.json(row['inputs'])
            with st.expander('Unchanged service response'):st.json(row['response'])
        else:st.info('Run an analysis to start a case history.')
        st.dataframe(case['events'][::-1],hide_index=True,width='stretch')
    with notes:
        with st.form(_prefix('note_form')):
            note=st.text_area('Analyst observation',max_chars=2000,key=_prefix('note'));save=st.form_submit_button('Add review note')
        if save:
            try:st.session_state['_cs2_casebook']=add_note(_book(),_id(),note);st.success('Saved as a user-supplied note. Model results and exposure status are unchanged.')
            except ServiceFault as error:st.error(error.message)
        for item in _case()['notes'][::-1]:
            with st.container(border=True):st.caption(item['at']+' / user-supplied observation, not a verified fact');st.text(item['text'])

def research_scorecard(runtime):
    view.hero('Research scorecard','Recorded final-test evidence, frozen model choices and limitations. This page never starts training or reopens test-set selection.')
    data=research_snapshot(runtime);overview=data['overview'];rows=overview['metrics'];st.dataframe(rows,hide_index=True,width='stretch')
    fig=go.Figure(go.Bar(y=[x['Dataset / task'] for x in rows],x=[x['Final macro-F1'] for x in rows],orientation='h',marker_color=['#176b87','#278c79','#278c79','#278c79','#9b8260','#9b8260']));fig.update_layout(height=390,xaxis={'range':[0,1],'title':'Recorded task macro-F1'},margin={'t':10},paper_bgcolor='white',plot_bgcolor='white');st.plotly_chart(fig,key='v2_final_metrics',width='stretch')
    st.caption('Tasks differ in labels, cohorts and difficulty; these bars do not establish one universal best model. CrisisMMD humanitarian performance remains a material limitation.')
    models=data['final_results'];selected=st.selectbox('Inspect final task',[x['model_id'] for x in models],format_func=lambda x:MODEL_NAMES.get(x,x),key='v2_research_task');row=next(x for x in models if x['model_id']==selected)
    a,b,c=st.columns(3);a.metric('Final macro-F1',f'{row["macro_f1"]:.4f}');b.metric('Final accuracy',f'{row["accuracy"]:.4f}');c.metric('Records',row['records'])
    if row.get('confusion_matrix'):
        fig=go.Figure(go.Heatmap(z=row['confusion_matrix'],x=[str(x) for x in row['classes']],y=[str(x) for x in row['classes']],colorscale='Blues',text=row['confusion_matrix'],texttemplate='%{text}'));fig.update_layout(height=350,xaxis_title='Predicted class',yaxis_title='Actual class',margin={'t':10});st.plotly_chart(fig,key='v2_final_confusion',width='stretch')
    st.write('Calibration: '+str(row['calibration_method'])+'. Raw model class decisions are retained; calibrated probabilities support confidence/review.')
    with st.expander('Class report, calibration and frozen evidence'):st.json({'classification_report':row.get('classification_report'),'log_loss':row.get('log_loss'),'raw_model_log_loss':row.get('raw_model_metrics',{}).get('log_loss'),'review_policy':overview['review_policy'],'freeze_sha256':overview['freeze_sha256'],'final_summary_sha256':overview['summary_sha256']})

def main(root):
    st.set_page_config(page_title='ChainShield | Investigation workspace v2',page_icon=':material/shield:',layout='wide')
    if not local_review_allowed(sys.argv,st.get_option('server.address')):st.error('Protected access is not enabled. Version 2 requires explicit loopback-only local review.');st.stop()
    try:
        root=Path(root).resolve();policy=json.loads((root/'configs/deployment/dashboard.v2.json').read_text(encoding='utf-8'))
        if policy!=EXPECTED or any(type(policy[k]) is not type(v) for k,v in EXPECTED.items()):raise ValueError('policy')
        st.markdown('<style>'+(Path(__file__).parent/'theme.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
        ensure_book();book=_book();st.sidebar.markdown('## ChainShield');st.sidebar.caption('Investigation workspace / v2')
        st.sidebar.selectbox('Active case',book['order'],format_func=lambda ident:book['cases'][ident]['title'],key='v2_active_case')
        page=st.sidebar.radio('Workspace',PAGES,key='v2_page');st.sidebar.caption('Local review / synthetic case context. No login, live generation or persistent history.')
        st.sidebar.button('Clear active case results',on_click=clear_case_callback);st.sidebar.button('Remove active case',on_click=remove_case_callback)
        notice=st.session_state.pop('_v2_notice',None)
        if notice:st.info(notice)
        st.caption('LOCAL REVIEW  |  GENERATION OFF  |  SESSION-ONLY CASES  |  EXPOSURE UNVERIFIED')
        runtime=get_runtime(str(root))
        {'Command centre':command_centre,'Shipment lab':shipment_lab,'Incident desk':incident_desk,'Evidence explorer':evidence_explorer,'Planning studio':planning_studio,'Case workspace':case_workspace,'Research scorecard':research_scorecard}[page](runtime)
    except Exception:st.error('This capability could not load consistently. Check the reviewed configuration and local assets; no substitute result was created.')
