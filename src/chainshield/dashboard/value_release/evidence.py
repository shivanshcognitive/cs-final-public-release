"""Business-facing evidence and reproducible, explicitly hypothetical walkthroughs."""
from pathlib import Path
import json
import streamlit as st
import plotly.graph_objects as go
from .workspace import fresh,DEFAULT_OBJECTIVE

def render(runtime,catalog,ui):
 ui.head('Value evidence & guided cases','See what the models add, what an investigation can establish, and how to complete a reviewed decision.')
 root=Path(runtime.root)
 a,b,c=st.tabs(['Predictive value','Guided investigations','Acceptance evidence'])
 with a:
  path=root/'artifacts/value-release/shipment-comparison-v1/results.json'
  if not path.exists():st.info('Versioned shipment comparison has not completed.');return
  evidence=json.loads(path.read_text());models=evidence['models']
  st.write('A useful model should improve estimates against simple alternatives. A more varied chart alone is not an improvement.')
  st.dataframe([{'Model':name,'Log loss (lower better)':m['log_loss'],'Brier error (lower better)':m['brier_score'],'Macro-F1 (higher better)':m['macro_f1'],'ROC AUC':m['roc_auc'],'Calibration':m['calibration']} for name,m in models.items()],hide_index=True,width='stretch')
  fig=go.Figure()
  fig.add_trace(go.Scatter(x=[m['log_loss'] for m in models.values()],y=list(models),mode='markers',marker={'size':13},name='Log loss'))
  fig.update_layout(title='Probability accuracy against simple alternatives',xaxis_title='Log loss — lower is better',height=300);st.plotly_chart(fig,width='stretch')
  delta=evidence['comparison'];st.write('Full-feature versus shipping-only log-loss difference: '+format(delta['full_minus_shipping_log_loss'],'.5f')+'; paired date-bootstrap 95% interval '+str([round(x,5) for x in delta['paired_date_bootstrap_95_percent_interval']])+'.')
  st.info('The richer model improves probability estimates in this temporal backtest, while classification F1 is effectively unchanged. The separate value-release service uses this candidate for source-bound historical records. The original model remains an explicit fallback for incomplete operator inputs.')
  st.caption('Comparison uses portions of original training records. Those records were used in previous research. This is not an untouched final test. Original final-test results remain separately available under Reports & research.')
 with b:
  path=root/'data/value-release/walkthroughs.json'
  if not path.exists():st.info('Walkthrough generation is pending.');return
  pack=json.loads(path.read_text(encoding='utf-8'));lookup={x['id']:x for x in pack['cases']}
  st.write(str(pack['unique_orders'])+' different historical orders, each paired with messages from both text datasets and a declared response scenario.')
  chosen=st.selectbox('Guided case',list(lookup),format_func=lambda k:k+' | order '+lookup[k]['order_id']+' | '+lookup[k]['title'],key='_value_case_pick');item=lookup[chosen]
  st.write('Order '+item['order_id']+' · '+item['country']+' · original date '+item['original_date'])
  st.warning(item['association'])
  st.dataframe([{'Dataset':m['dataset'],'Message ID':m['id'],'Text':m['text']} for m in item['messages']],hide_index=True,width='stretch')
  def activate():
   ui.permission('shipment');ui.permission('triage');value=fresh();value['orders']=[item['order_id']];value['incidents']=[{key:m[key] for key in ['id','dataset','type_eligible']} for m in item['messages']];value['associations']={item['order_id']:[m['id'] for m in item['messages']]};value['scenario']=item['scenario'];value['objective']=DEFAULT_OBJECTIVE;ui.store(value);st.session_state['_reviewer_knowledge_question']=item['guidance_question'];st.session_state.pop('_reviewer_objective',None);ui.navigate('Investigation room')
  confirm=st.checkbox('I have downloaded any current investigation and want to start this guided case',key='_value_replace_case')
  st.button('Start this guided investigation',disabled=not confirm or not ui.allowed('shipment') or not ui.allowed('triage'),on_click=activate,type='primary')
  st.write('Expected workflow:')
  for i,step in enumerate(item['expected_steps'],1):st.write(str(i)+'. '+step)
  st.caption('Cases are curated for demonstration coverage. Their pairing is hypothetical, their dates are unchanged, and they are not an accuracy benchmark. Predictions are recomputed when you assess the selected records.')
 with c:
  st.write('Predictive value: measured comparison above. Investigation value: tool correctness, evidence relevance and clarification still require live orchestration review. Operational usability: local regression checks have passed; hosted user acceptance remains pending.')
  st.dataframe([{'Check':'First-click results, dataset switching, associations, nested report selector, replay navigation','Evidence':'16 local interface/integration tests passed','Limit':'Not a hosted browser acceptance result'},{'Check':'Shipment probability comparison','Evidence':'Four CPU models, calibration holdout, 500 date-block bootstrap samples','Limit':'Historical training-side temporal backtest'},{'Check':'Live agent investigation','Evidence':'Pending capped-key live evaluation','Limit':'Mocks verify contracts, not model quality'},{'Check':'Time savings or avoided delays','Evidence':'Not measured','Limit':'Do not claim business savings'}],hide_index=True,width='stretch')
  st.info('A completed decision should state what was predicted, what evidence supports the investigation, what remains unknown, and which proposed response fits the declared constraints. No carrier action is executed by this application.')