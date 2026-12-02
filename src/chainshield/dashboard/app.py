"""Six local-review pages. No login bypass for public deployment and no live key input."""
from pathlib import Path
import sys,json
import streamlit as st
import plotly.graph_objects as go
from .controller import DashboardRuntime,PAGES,MODEL_NAMES,local_review_allowed,safe_source_url,probability_rows,scenario_request

@st.cache_resource(show_spinner=False)
def get_runtime(root):return DashboardRuntime(root)

def run_action(key,fn,inputs):
    try:
        with st.spinner('Running local analysis...'):response=fn()
        st.session_state['_result_'+key]={'response':response,'inputs':inputs}
    except Exception:
        st.session_state['_result_'+key]={'response':{'status':'error','error':{'code':'DASHBOARD_ACTION_FAILED','message':'The action could not complete. Check the local assets and configuration.'}},'inputs':inputs}

def saved(key):
    item=st.session_state.get('_result_'+key)
    if item:
        st.caption('Showing the last submitted analysis. Change the form and submit to run again.')
        with st.expander('Submitted inputs'):st.json(item['inputs'])
        return item['response']
    return None

def response_ok(response):
    if response.get('error'):
        e=response['error'];st.error(str(e.get('code','ERROR'))+': '+str(e.get('message','Analysis unavailable')));return False
    if response.get('status') in {'error','invalid_input'}:st.error('This result was not accepted.');return False
    return True

def prediction(value,key):
    label=value.get('label');raw=value.get('raw_label');status=value.get('status')
    cols=st.columns(3);cols[0].metric('Accepted label',str(label) if label is not None else 'Review required');cols[1].metric('Raw model suggestion',str(raw) if raw is not None else 'Not executed');confidence=value.get('confidence');cols[2].metric('Calibrated class confidence',f'{confidence:.1%}' if confidence is not None else 'Unavailable')
    if status!='predicted':st.warning('Review is required; the raw suggestion is not an accepted classification.')
    reasons=value.get('reason_codes',[])
    if reasons:st.write('Review reasons: '+', '.join(reasons))
    for text in value.get('warnings',[]):st.warning(text)
    rows=probability_rows(value)
    if rows:
        fig=go.Figure()
        for kind in ['Raw model','Calibrated']:
            data=[x for x in rows if x['Representation']==kind]
            fig.add_bar(name=kind,x=[x['Class'] for x in data],y=[x['Probability'] for x in data])
        fig.update_layout(barmode='group',yaxis={'range':[0,1],'title':'Model probability'},xaxis_title='Task class',height=330,margin={'t':20})
        st.plotly_chart(fig,key=key+'_probability',width='stretch')
    st.caption('Confidence does not verify an incident, shipment exposure or the effectiveness of an action.')
    explanation=value.get('explanation',{})
    with st.expander('Feature contributions and model provenance'):
        if explanation.get('available') and explanation.get('terms'):
            terms=explanation['terms'];fig=go.Figure(go.Bar(x=[x['contribution'] for x in terms],y=[x['feature'] for x in terms],orientation='h',marker_color=['#176B87' if x['contribution']>=0 else '#BA5C47' for x in terms]));fig.update_layout(xaxis_title='Fitted log-odds contribution',height=max(300,len(terms)*23),margin={'t':10})
            st.plotly_chart(fig,key=key+'_terms',width='stretch');st.caption('Conditional fitted contributions, not causal effects.')
        st.json({'calibration_method':value.get('calibration_method'),'model_version':value.get('model_version'),'provenance':value.get('provenance'),'details':value.get('details')})

def incident_result(response,key):
    if not response_ok(response):return
    value=response.get('result',{});st.caption('Dataset: '+str(value.get('dataset'))+' | report retained | shipment exposure unknown')
    for model,item in value.get('tasks',{}).items():
        st.subheader(MODEL_NAMES.get(model,model));prediction(item,key+'_'+model)
    if value.get('task_errors'):st.error('One or more task models are unavailable.');st.json(value['task_errors'])
    if value.get('conflicts'):st.warning('Task disagreement or screening review: '+', '.join(value['conflicts']))
    with st.expander('Task execution details'):st.json(value.get('execution_trace',[]))

def evidence_result(response,key):
    if not response_ok(response):return
    value=response.get('result',{});evidence=value.get('evidence',[])
    if not evidence:st.warning('No evidence was retrieved.');return
    st.caption('Retrieved excerpts are guidance, not verified event reports. Ranking scores are not confidence.')
    for n,item in enumerate(evidence,1):
        with st.expander(str(n)+'. '+str(item.get('document_id','Source'))+' | '+str(item.get('citation_id','')),expanded=n==1):
            if item.get('planned_design'):st.warning('Project design record; not evidence of implemented behavior.')
            st.text(item.get('context_prefix',''));st.text(item.get('text',''));st.caption(str(item.get('scope','')))
            url=safe_source_url(item.get('source'))
            if url:st.link_button('Open source',url)
            st.caption('Citation: '+str(item.get('citation_id')))
            st.json({'source_kind':item.get('source_kind'),'source_sha256':item.get('source_sha256'),'locator':item.get('locator'),'ranking_score':item.get('retrieval_score')},expanded=False)
    with st.expander('Retrieval provenance'):st.json(value.get('provenance',{}))

def scenario_result(response):
    if not response_ok(response):return
    value=response.get('result',{});bundle=value.get('requested_bundle',{});exposure=value.get('exposure',{})
    cols=st.columns(3);cols[0].metric('Hypothetical budget (INR)',value.get('budget_inr',''));cols[1].metric('Requested total (INR)',bundle.get('assumed_total_cost_inr',''));cols[2].metric('Exposure status',exposure.get('effective_status','unknown'))
    if bundle.get('permitted'):st.success('Requested action set meets the hypothetical constraints. No action was executed.')
    else:st.warning('Requested action set does not meet the hypothetical constraints.');st.write(', '.join(bundle.get('reasons',[])))
    st.dataframe(value.get('action_decisions',[]),hide_index=True,width='stretch')
    with st.expander('Original values and scenario overrides'):st.json({'original':value.get('original'),'overrides':value.get('overrides'),'exposure':exposure})
    with st.expander('Feasible and rejected combinations'):st.json({'feasible':value.get('feasible_bundles'),'rejected':value.get('rejected_bundles')})
    st.caption('Costs and approval/contact declarations are illustrative. This does not verify authorization, estimate mitigation benefit or execute actions.')

def shipment_fields(prefix):
    order=st.text_input('Order reference',value='synthetic-review-order',key=prefix+'_order')
    mode=st.selectbox('Shipping mode',['First Class','Second Class','Standard Class','Same Day'],key=prefix+'_mode')
    days=st.number_input('Scheduled shipping days',min_value=0.0,max_value=365.0,value=1.0,step=1.0,key=prefix+'_days')
    eligible=st.checkbox('I confirm this input is suitable for the DataCo research model',key=prefix+'_eligible')
    return {'record':{'order_id':order,'shipping_mode':mode,'scheduled_shipping_days':days},'domain_eligible':eligible}

def incident_fields(prefix,dataset):
    text=st.text_area('Incident text',value='Flood rescue volunteers need clean water and food.',max_chars=20000,key=prefix+'_text')
    eligible=st.checkbox('I confirm this text is suitable for the selected dataset model',key=prefix+'_eligible')
    value={'dataset':dataset,'text':text,'domain_eligible':eligible,'type_eligible':False}
    if dataset=='india_nepal':
        value['type_eligible']=st.checkbox('I confirm the flood/earthquake type task is applicable',key=prefix+'_type_eligible')
        hint=st.selectbox('Declared hazard (optional)',['Unknown','flood','earthquake','hurricane','wildfire'],key=prefix+'_hint')
        value['disaster_type_hint']=None if hint=='Unknown' else hint
    return value

def scenario_fields(prefix):
    st.caption('Hypothetical scenario only. Preserve original records; enter any alternative date separately.')
    budget=st.text_input('Budget (INR)',value='500.00',key=prefix+'_budget')
    actions=st.multiselect('Requested illustrative actions',['MONITOR','CARRIER_CONFIRMATION','EXPEDITED_REVIEW','ALTERNATIVE_QUOTE'],default=['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],key=prefix+'_actions')
    contacts=st.multiselect('Available contacts (scenario declaration)',['carrier','provider'],default=['carrier'],key=prefix+'_contacts')
    operations=st.checkbox('Operations approval is assumed in this scenario',key=prefix+'_operations')
    order=st.text_input('Original order reference',value='synthetic-review-order',key=prefix+'_order')
    original_date=st.text_input('Original recorded date (optional)',value='',key=prefix+'_original_date')
    outcome=st.selectbox('Original recorded late-delivery outcome',['Unknown','0','1'],key=prefix+'_outcome')
    scenario_date=st.text_input('Hypothetical date override (optional)',value='',key=prefix+'_scenario_date')
    exposure=st.selectbox('Shipment exposure declaration',['unknown','user_supplied','hypothetical'],key=prefix+'_exposure')
    return scenario_request(budget=budget,actions=actions,contacts=contacts,operations=operations,order_id=order,original_date=original_date,original_outcome=outcome,scenario_date=scenario_date,exposure=exposure)

def overview(runtime):
    st.header('One workspace for independent findings and scenario review')
    st.write('Inspect shipment risk, classify incident text, retrieve guidance and review hypothetical response options. Combine findings without assuming that a disaster caused a shipment delay.')
    a,b,c=st.columns(3);a.metric('Datasets','3');b.metric('Frozen task models','6');c.metric('Execution','CPU / local')
    data=runtime.overview();st.subheader('Recorded final-test results');st.dataframe(data['metrics'],hide_index=True,width='stretch')
    st.caption('These are saved final-test measurements, not a new evaluation. Different datasets and tasks are not directly interchangeable.')
    st.info('DataCo estimates historical delivery risk. India-Nepal supports relevance, flood/earthquake type and humanitarian tasks. CrisisMMD supports text-only informative and humanitarian tasks.')
    with st.expander('Research decisions and evidence boundaries'):
        st.write('Runtime models use the frozen logistic-regression pipelines. Neural models remain research comparisons. Original data and outcomes are preserved. Calibration supports confidence/review and does not verify truth. No causal disaster-to-shipment link is established.')
        st.json({'freeze_sha256':data['freeze_sha256'],'final_summary_sha256':data['summary_sha256'],'review_policy':data['review_policy']})

def shipment_page(runtime):
    st.header('Shipment risk');st.caption('Historical late-delivery risk using order-creation fields. No disaster adjustment is applied.')
    with st.form('shipment_form'):
        value=shipment_fields('shipment');submitted=st.form_submit_button('Predict shipment risk')
    if submitted:run_action('shipment',lambda:runtime.shipment(value['record'],value['domain_eligible']),value)
    response=saved('shipment')
    if response and response_ok(response):prediction(response['result'],'shipment')

def incident_page(runtime):
    st.header('Incident analysis');st.caption('Choose one dataset taxonomy. Input eligibility and model confidence do not establish event truth.')
    dataset=st.selectbox('Dataset',['india_nepal','crisismmd'],key='incident_dataset')
    with st.form('incident_form_'+dataset):
        value=incident_fields('incident_'+dataset,dataset);submitted=st.form_submit_button('Analyze incident')
    if submitted:run_action('incident_'+dataset,lambda:runtime.incident(**value),value)
    response=saved('incident_'+dataset)
    if response:incident_result(response,'incident_'+dataset)

def knowledge_page(runtime):
    st.header('Knowledge search');st.caption('Search the pinned guidance collection. Written Luna synthesis is disabled in this local UI batch.')
    with st.form('knowledge_form'):
        question=st.text_input('Question',value='What should a humanitarian logistics assessment investigate before a response is planned?',max_chars=2000,key='knowledge_question')
        scope=st.selectbox('Source scope',['operational_guidance','project_policy','mixed','auto'],key='knowledge_scope');submitted=st.form_submit_button('Search guidance')
    if submitted:run_action('knowledge',lambda:runtime.knowledge(question,scope),{'question':question,'scope':scope})
    response=saved('knowledge')
    if response:evidence_result(response,'knowledge')

def scenario_page(runtime):
    st.header('Scenario planning')
    with st.form('scenario_form'):
        value=scenario_fields('scenario');submitted=st.form_submit_button('Check scenario constraints')
    if submitted:run_action('scenario',lambda:runtime.scenario(value),value)
    response=saved('scenario')
    if response:scenario_result(response)

def combined_page(runtime):
    st.header('Combined workflow');st.caption('Run the bounded intelligence, knowledge and planning workflow. Dataset results remain separate; shipment exposure is not inferred.')
    # Section switches sit outside the form so selected controls appear immediately.
    cols=st.columns(4)
    ship=cols[0].checkbox('Include shipment',value=True,key='combined_use_shipment')
    india=cols[1].checkbox('Include India-Nepal',value=True,key='combined_use_india')
    crisis=cols[2].checkbox('Include CrisisMMD',value=False,key='combined_use_crisis')
    plan=cols[3].checkbox('Include scenario',value=True,key='combined_use_scenario')
    with st.form('combined_form'):
        question=st.text_input('Guidance question (optional)',value='What carrier checks support road transport planning?',max_chars=2000,key='combined_question');value={'question':question if question.strip() else None,'incidents':[],'generate':False}
        if ship:
            with st.expander('Shipment inputs',expanded=True):value['shipment']=shipment_fields('combined_ship')
        if india:
            with st.expander('India-Nepal inputs',expanded=True):value['incidents'].append(incident_fields('combined_india','india_nepal'))
        if crisis:
            with st.expander('CrisisMMD text inputs',expanded=True):value['incidents'].append(incident_fields('combined_crisis','crisismmd'))
        if plan:
            with st.expander('Hypothetical scenario',expanded=False):value['scenario']=scenario_fields('combined_plan')
        submitted=st.form_submit_button('Run combined workflow')
    if submitted:run_action('combined',lambda:runtime.combined(value),value)
    response=saved('combined')
    if not response:return
    if not response_ok(response):
        if response.get('result'):st.dataframe(response['result'].get('trace',[]),hide_index=True)
        return
    data=response['result'];st.subheader('Workflow state: '+data['status']);st.dataframe(data['trace'],hide_index=True,width='stretch')
    if data.get('errors'):st.warning('Some steps need attention. Available results are retained.');st.json(data['errors'])
    info=data['intelligence']
    if info.get('shipment'):
        st.subheader('Shipment finding')
        if response_ok(info['shipment']):prediction(info['shipment']['result'],'combined_shipment')
    for n,item in enumerate(info.get('incidents',[])):
        st.subheader('Incident finding '+str(n+1));incident_result(item,'combined_incident_'+str(n))
    if data.get('knowledge'):st.subheader('Retrieved guidance');evidence_result(data['knowledge'],'combined_evidence')
    if data.get('scenario'):st.subheader('Hypothetical plan');scenario_result(data['scenario'])
    report=(data.get('report') or {}).get('result') or {};generation=report.get('generation',{})
    st.caption('Generation state: '+str(generation.get('state','unavailable'))+' | no live synthesis requested')
    with st.expander('Integrity checks and full report'):st.json({'checks':data.get('validation'),'provenance':data.get('provenance'),'report':data.get('report')})

def main(root):
    st.set_page_config(page_title='ChainShield | Decision support',page_icon=':material/shield:',layout='wide')
    st.title('ChainShield');st.caption('Supply-chain risk and humanitarian logistics decision support')
    if not local_review_allowed(sys.argv,st.get_option('server.address')):
        st.error('Protected application access is not enabled. Start explicitly in loopback-only local review mode. Login and public deployment controls are pending.');st.stop()
    st.warning('Local review mode | Login and public hosting are not enabled | Live generation is disabled')
    page=st.sidebar.radio('Workspace',PAGES,key='workspace_page')
    st.sidebar.caption('Results are held in this session. This batch does not save investigations or accept API keys.')
    if st.sidebar.button('Clear review results',key='clear_results'):
        for key in list(st.session_state):
            if key.startswith('_result_'):del st.session_state[key]
    try:
        runtime=get_runtime(str(Path(root).resolve()))
        {'Overview':overview,'Shipment risk':shipment_page,'Incident analysis':incident_page,'Knowledge search':knowledge_page,'Scenario planning':scenario_page,'Combined workflow':combined_page}[page](runtime)
    except Exception:
        st.error('This capability is unavailable. Check the local configuration and verified assets. No substitute result was created.')
