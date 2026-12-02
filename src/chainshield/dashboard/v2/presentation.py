"""Outcome-first presentation. Every displayed estimate comes from saved service output."""
import html
import streamlit as st
import plotly.graph_objects as go
from ..controller import probability_rows,safe_source_url,MODEL_NAMES

def card_html(label,value,detail=''):
    return '<div class="cs-card"><div class="label">'+html.escape(str(label))+'</div><div class="value">'+html.escape(str(value))+'</div><div class="detail">'+html.escape(str(detail))+'</div></div>'
def cards(items):
    cols=st.columns(len(items))
    for col,item in zip(cols,items):col.markdown(card_html(*item),unsafe_allow_html=True)
def hero(title,subtitle,kicker='CHAINSHIELD / INVESTIGATION WORKSPACE'):
    st.markdown('<div class="cs-hero"><div class="cs-kicker">'+html.escape(kicker)+'</div><h1>'+html.escape(title)+'</h1><p>'+html.escape(subtitle)+'</p></div>',unsafe_allow_html=True)
def pretty(value):
    if value is None:return 'Review required'
    if value==0:return 'On-time class'
    if value==1:return 'Late-delivery class'
    return str(value).replace('_',' ').capitalize()
def ready(response):
    if not response:return False
    if response.get('error'):
        error=response['error'];st.error(str(error.get('code','ERROR'))+': '+str(error.get('message','Analysis unavailable')));return False
    if response.get('status') in {'error','invalid_input'}:st.error('The response was not accepted.');return False
    return True

def prediction(value,key):
    label=value.get('label');raw=value.get('raw_label');confidence=value.get('confidence');details=value.get('details',{})
    risk=details.get('late_risk_probability')
    cards([('Model outcome',pretty(label),'Raw suggestion: '+pretty(raw)),('Late-risk estimate' if risk is not None else 'Class confidence',f'{risk if risk is not None else confidence:.1%}' if risk is not None or confidence is not None else 'Unavailable','Model estimate; not incident verification'),('Review status','Ready for review' if value.get('status')=='predicted' else 'Review required',str(value.get('status','unknown')).replace('_',' '))])
    if value.get('reason_codes'):st.warning('Review reasons: '+', '.join(value['reason_codes']))
    for warning in value.get('warnings',[]):st.warning(warning)
    tabs=st.tabs(['Probability profile','Why this result','Model record'])
    with tabs[0]:
        rows=probability_rows(value)
        if rows:
            fig=go.Figure()
            for kind,color in [('Raw model','#b9c9da'),('Calibrated','#176b87')]:
                data=[x for x in rows if x['Representation']==kind]
                fig.add_bar(name=kind,y=[pretty(x['Class']) if not str(x['Class']).isdigit() else pretty(int(x['Class'])) for x in data],x=[x['Probability'] for x in data],orientation='h',marker_color=color)
            fig.update_layout(barmode='group',xaxis={'range':[0,1],'tickformat':'.0%','title':'Task probability'},height=max(270,len(rows)*23),margin={'t':10,'l':15},legend={'orientation':'h'},paper_bgcolor='white',plot_bgcolor='white')
            st.plotly_chart(fig,key=key+'_prob',width='stretch')
        else:st.info('No probability was produced for this guarded task.')
        st.caption('Raw class selection and calibrated confidence are separate. Neither establishes event truth, exposure or action effectiveness.')
    with tabs[1]:
        explanation=value.get('explanation',{});terms=explanation.get('terms',[])
        if explanation.get('available') and terms:
            selected=sorted(terms,key=lambda x:abs(x['contribution']),reverse=True)[:12][::-1]
            names=[x['feature'].replace('categorical__shipping_mode_','Shipping mode: ').replace('numeric__scheduled_shipping_days','Scheduled days') for x in selected]
            fig=go.Figure(go.Bar(x=[x['contribution'] for x in selected],y=names,orientation='h',marker_color=['#176b87' if x['contribution']>=0 else '#c27658' for x in selected]));fig.update_layout(height=max(290,len(selected)*28),xaxis_title='Fitted log-odds contribution',margin={'t':10},paper_bgcolor='white',plot_bgcolor='white');st.plotly_chart(fig,key=key+'_why',width='stretch')
            st.caption('These fitted feature contributions explain the model score, not a causal effect. Intercept and omitted terms are retained in the model record.')
        else:st.info('Explanation unavailable or this model task was not executed.')
    with tabs[2]:st.json(value)

def incident(response,key):
    if not ready(response):return
    value=response.get('result',{});st.caption('Taxonomy: '+str(value.get('dataset'))+' | report retained | event unverified | shipment exposure unknown')
    tasks=value.get('tasks',{})
    if tasks:
        tabs=st.tabs([MODEL_NAMES.get(k,k).split(' / ')[-1].capitalize() for k in tasks])
        for tab,(name,item) in zip(tabs,tasks.items()):
            with tab:prediction(item,key+'_'+name)
    if value.get('task_errors'):st.error('Some task models failed; retained results require review.');st.json(value['task_errors'])
    if value.get('conflicts'):st.warning('Cross-task review: '+', '.join(value['conflicts']))

def evidence_items(items,key,bookmark_callback=None):
    for n,item in enumerate(items):
        with st.container(border=True):
            cols=st.columns([5,1]);cols[0].subheader(str(item.get('document_id','Source'))+' / excerpt '+str(n+1))
            if item.get('planned_design'):cols[0].warning('Project design record, not verified implementation evidence.')
            if bookmark_callback is not None and cols[1].button('Bookmark',key=key+'_bookmark_'+str(n)):
                bookmark_callback(item)
            st.text(item.get('context_prefix',''));st.text(item.get('text',''))
            st.caption(str(item.get('scope','')))
            url=safe_source_url(item.get('source'))
            if url:st.link_button('Read source',url)
            st.code(str(item.get('citation_id','')),language=None)
            with st.expander('Citation and source record'):st.json({'citation_id':item.get('citation_id'),'source':item.get('source'),'source_kind':item.get('source_kind'),'source_sha256':item.get('source_sha256'),'locator':item.get('locator'),'ranking_score':item.get('retrieval_score')})

def scenario(response,key):
    if not ready(response):return
    value=response['result'];bundle=value.get('requested_bundle',{});budget=value.get('budget_inr','0');cost=bundle.get('assumed_total_cost_inr','0');permitted=bundle.get('permitted',False)
    cards([('Scenario budget','INR '+budget,'Hypothetical available amount'),('Requested action total','INR '+cost,'Combined set, not individual-only checks'),('Constraint outcome','Eligible' if permitted else 'Not eligible','Hypothetical eligibility only'),('Shipment exposure',value.get('exposure',{}).get('effective_status','unknown'),'No causal delay link established')])
    fig=go.Figure(go.Bar(x=['Budget','Requested action set'],y=[float(budget),float(cost)],marker_color=['#176b87','#278c79' if permitted else '#c27658'],text=[budget,cost],textposition='outside'));fig.update_layout(height=290,yaxis_title='Illustrative INR',margin={'t':20},paper_bgcolor='white',plot_bgcolor='white');st.plotly_chart(fig,key=key+'_budget',width='stretch')
    if not permitted:st.warning('Requested combination rejected: '+', '.join(bundle.get('reasons',[])))
    else:st.success('The requested set meets the scenario rules. No external action was executed.')
    tabs=st.tabs(['Action checks','Combination comparison','Original vs hypothetical','Policy record'])
    with tabs[0]:st.dataframe(value.get('action_decisions',[]),hide_index=True,width='stretch')
    with tabs[1]:
        groups=[]
        for label,field in [('Eligible','feasible_bundles'),('Rejected','rejected_bundles')]:
            for item in value.get(field,[]):groups.append({'Action set':', '.join(item.get('action_ids',[])) or 'No action','Cost (INR)':item.get('assumed_total_cost_inr'),'Eligibility':label,'Reasons':', '.join(item.get('reasons',[]))})
        st.dataframe(groups,hide_index=True,width='stretch');st.caption('Eligibility is not a recommended or optimal response; costs and prerequisites are illustrative.')
    with tabs[2]:
        a,b=st.columns(2);a.write('Original recorded values');a.json(value.get('original',{}));b.write('Hypothetical overrides');b.json(value.get('overrides',{}));st.json(value.get('exposure',{}))
    with tabs[3]:st.json(value)
    st.caption('Charts approximate the recorded decimal amounts for display. Exact budget and prerequisite checks are performed by the shared scenario service.')

def workflow(response,key):
    if not ready(response):
        if response and response.get('result'):st.dataframe(response['result'].get('trace',[]),hide_index=True)
        return
    value=response['result'];model=value.get('intelligence',{});guidance=(value.get('knowledge') or {}).get('result') or {}
    cards([('Workflow state',value['status'].replace('_',' '),'Bounded six-stage service workflow'),('Incident streams',len(model.get('incidents',[])),'Taxonomies remain separate'),('Evidence excerpts',len(guidance.get('evidence',[])),'Retrieved guidance, not event verification'),('Boundary checks','Passed' if all(value.get('validation',{}).values()) else 'Review','Preservation and action boundaries')])
    if value.get('errors'):st.warning('Partial workflow: available findings are retained.');st.json(value['errors'])
    summary,findings,evidence,planning,trace=st.tabs(['Briefing','Model findings','Guidance evidence','Planning','Trace & integrity'])
    with summary:
        ship=model.get('shipment');plan=(value.get('scenario') or {}).get('result')
        if ship and ship.get('result'):
            risk=ship['result'].get('details',{}).get('late_risk_probability');st.write('Shipment: historical late-risk estimate '+(f'{risk:.1%}' if risk is not None else 'unavailable')+'.')
        for row in model.get('incidents',[]):
            data=row.get('result') or {};st.write('Incident stream: '+str(data.get('dataset','unavailable'))+'; '+str(len(data.get('tasks',{})))+' separate task outputs retained.')
        if plan:st.write('Hypothetical action set: '+('within declared constraints' if plan['requested_bundle']['permitted'] else 'rejected by declared constraints')+'.')
        st.info('Independent findings are presented together for review. This case does not verify an event, shipment exposure, a common event across datasets, or intervention benefit.')
        st.caption('Live written synthesis is disabled in this local-review stage.')
    with findings:
        if model.get('shipment'):
            st.subheader('DataCo shipment finding')
            if ready(model['shipment']):prediction(model['shipment']['result'],key+'_ship')
        for n,item in enumerate(model.get('incidents',[])):
            st.subheader('Incident stream '+str(n+1));incident(item,key+'_inc_'+str(n))
    with evidence:
        if value.get('knowledge') and ready(value['knowledge']):evidence_items(guidance.get('evidence',[]),key+'_evidence')
        else:st.info('No guidance evidence available for this workflow.')
    with planning:
        if value.get('scenario'):scenario(value['scenario'],key+'_plan')
        else:st.info('No scenario was requested.')
    with trace:
        st.dataframe(value.get('trace',[]),hide_index=True,width='stretch');st.json(value.get('validation',{}));st.json(value.get('provenance',{}))
        with st.expander('Full retained report'):st.json(value.get('report'))
