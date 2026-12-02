"""Admin-only isolated chat over synthetic demo records; no shared investigation writes."""
from dataclasses import asdict
from datetime import datetime,timezone
import json
import streamlit as st
from chainshield.services.types import ServiceFault
from chainshield.dashboard.release.session import require
from chainshield.dashboard.release.continuity import scan
from chainshield.dashboard.controller import safe_source_url
from .brain import Brain,Answer
from .agent import Agent
from .llm import Luna,MODEL
STATE='_admin_chat_context';HISTORY='_admin_chat_history';MEMORY='_admin_chat_memory';PROVIDER='_admin_chat_provider';USAGE='_admin_chat_usage'

def authorize(state,config):
 identity=require(state,config,'read')
 if identity.account!='app_admin_01' or identity.role!='app_admin':
  raise ServiceFault('AUTH_FORBIDDEN','Ask ChainShield is restricted to app_admin_01 with the app_admin role')
 return identity

def initialize(state):
 state.setdefault(STATE,{'selection':[],'messages':[],'last_order':None,'eligible':False})
 state.setdefault(HISTORY,[]);state.setdefault(MEMORY,[]);state.setdefault(USAGE,{'attempts':0,'reported_cost_usd':0.0})

def clear_chat(state):
 state[HISTORY]=[];state[MEMORY]=[]
 state[STATE]={'selection':[],'messages':[],'last_order':None,'eligible':False}

def disconnect(state):
 provider=state.pop(PROVIDER,None)
 if provider is not None:
  state[USAGE]={'attempts':provider.calls,'reported_cost_usd':provider.cost}
  provider.close()
 state.pop('_admin_chat_key_entry',None)
 state['_admin_chat_use_ai']=False

def connect(state,config,key,model,transport=None):
 authorize(state,config);require(state,config,'generate');initialize(state)
 usage=state[USAGE]
 new=Luna(key,model=model,transport=transport,calls=usage['attempts'],cost=usage['reported_cost_usd'])
 disconnect(state);state[PROVIDER]=new
 # Construction performs no provider request. Never copy the key to conversation state.
 state.pop('_admin_chat_key_entry',None)

def answer(state,config,runtime,root,text,*,use_ai=False,confirmed=False):
 authorize(state,config);initialize(state)
 if not isinstance(text,str) or not text.strip() or len(text)>1000:
  raise ServiceFault('CHAT_INPUT','Enter between one and one thousand characters')
 try:scan(text)
 except ServiceFault:raise ServiceFault('CHAT_INPUT','Remove credential-like text before submitting') from None
 if use_ai:
  require(state,config,'generate')
  if confirmed is not True:raise ServiceFault('PROVIDER_CONSENT','Confirm the chat contains only public or synthetic information')
  if PROVIDER not in state:raise ServiceFault('PROVIDER_DISABLED','Configure the separate chat model and key first')
 # Use the same key-free frozen service layer, with this page's independent synthetic-demo context.
 base=getattr(runtime,'base',runtime)
 brain=Brain(base,root,state[STATE])
 try:
  result=Agent(brain,state[PROVIDER],state[MEMORY]).run(text) if use_ai else brain.answer(text)
 except ServiceFault as error:
  result=Answer('The chat model request did not complete: '+error.message+'. No replacement AI conclusion was invented.',facts=['Error: '+error.code])
 finally:
  provider=state.get(PROVIDER)
  if provider:state[USAGE]={'attempts':provider.calls,'reported_cost_usd':provider.cost}
 # Separate namespace; main selections, reports and mission history are never written here.
 state[HISTORY]=(state[HISTORY]+[{'role':'user','text':text},{'role':'assistant','answer':asdict(result),'mode':'agent' if use_ai else 'built-in'}])[-40:]
 return result

def render_answer(value):
 if value.get('headline'):st.subheader(value['headline'])
 st.markdown(value.get('text',''))
 if value.get('table'):st.dataframe(value['table'],hide_index=True,width='stretch')
 if value.get('reasons'):st.dataframe([{'Model term':x[0],'Contribution':x[1]} for x in value['reasons']],hide_index=True,width='stretch')
 for fact in value.get('facts',[]):st.caption(str(fact))
 for quote in value.get('quotes',[]):
  with st.expander('Retrieved guidance | '+str(quote.get('source','Source'))[:150]):
   st.write(quote.get('text',''));st.caption(quote.get('source',''))
 if value.get('trace'):
  with st.expander('Actual chat tool calls'):
   st.dataframe(value['trace'],hide_index=True,width='stretch')
 if value.get('steps'):st.caption(' | '.join(map(str,value['steps'])))
 if value.get('checks'):st.caption('Recorded workflow checks: '+str(value['checks']))
 for item in value.get('open',[]):st.caption('Needs review: '+str(item))

def render(runtime,root,config,*,compact=False):
 authorize(st.session_state,config);initialize(st.session_state)
 (st.subheader if compact else st.title)('Ask ChainShield')
 st.caption('Isolated admin chat: its own selections, conversation, model and private key.')
 st.warning('Synthetic demo: 24 older orders and demo messages. Separate from the main investigation; no external actions execute.')
 with st.expander('Demo scope and model details'):
  st.caption('Models and guidance services are reused. Synthetic orders use the frozen shipping-profile model, not the source-bound historical XGBoost estimator. Current application Response planning remains a separate workspace.')
 with st.expander('Chat model and private key',expanded=not compact and PROVIDER not in st.session_state):
  st.text_input('Chat OpenRouter model ID',value=MODEL,key='_admin_chat_model',max_chars=150)
  st.text_input('Chat private OpenRouter key',type='password',key='_admin_chat_key_entry',max_chars=512)
  def configure():
   try:
    connect(st.session_state,config,st.session_state.get('_admin_chat_key_entry',''),st.session_state.get('_admin_chat_model',MODEL))
    st.session_state['_admin_chat_notice']='Chat provider configured. No inference request has been made.'
   except ServiceFault as error:st.session_state['_admin_chat_notice']=error.code+': '+error.message
   finally:st.session_state.pop('_admin_chat_key_entry',None)
  st.button('Use this model and key for chat only',on_click=configure)
  st.button('Disconnect chat provider',on_click=lambda:disconnect(st.session_state))
  provider=st.session_state.get(PROVIDER)
  if provider:st.write('Active chat model: '+provider.model)
  st.caption('Any explicit OpenRouter model ID can be entered. Tool calling and provider routing must be compatible; failures are shown explicitly. No application request-count or USD cap. Provider credit and rate limits apply. No automatic retries.')
 if '_admin_chat_notice' in st.session_state:st.info(st.session_state.pop('_admin_chat_notice'))
 context=st.session_state[STATE]
 with st.expander('Chat options and selections',expanded=not compact):
  context['eligible']=st.checkbox('I declare the synthetic demonstration inputs suitable for model inspection; this does not verify event truth or exposure',value=context.get('eligible',False),key='_admin_chat_eligible')
  st.write('Chat orders: '+(', '.join(context['selection']) or 'None selected'))
  st.write('Chat messages: '+(', '.join(context['messages']) or 'None selected'))
  use_ai=st.checkbox('Use the separate chat model for submitted messages',key='_admin_chat_use_ai',disabled=PROVIDER not in st.session_state)
  consent=st.checkbox('I confirm submitted chat text and demo tool results contain only public or synthetic information',key='_admin_chat_consent')
  st.caption('Without AI mode, deterministic request routing still runs the real saved services. Clear chat resets only chat history/selections. Recent display retains forty entries; this is not a request allowance.')
  st.button('Clear chat history and selections',on_click=lambda:clear_chat(st.session_state))
 st.caption('Try: Analyze all orders | Why is order 1006 risky? | Add order 1006 and SIG-01 | Investigate my case | Help')
 with st.container(height=300 if compact else 500,border=False,key='chainshield_admin_chat_history'):
  for item in st.session_state[HISTORY]:
   with st.chat_message(item['role']):
    if item['role']=='user':st.write(item['text'])
    else:
     if item.get('mode')=='agent':st.caption('AI draft for review. Numeric checks do not verify semantic support or event truth.')
     render_answer(item['answer']);st.caption('Mode: '+item.get('mode','built-in'))
 prompt=st.chat_input('Ask about the synthetic demo orders, messages, models or guidance',max_chars=1000,key='_admin_chat_input')
 if prompt:
  try:
   with st.spinner('Running chat tools...'):answer(st.session_state,config,runtime,root,prompt,use_ai=bool(use_ai),confirmed=consent)
   if compact:
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    context=get_script_run_ctx()
    st.rerun(scope='fragment' if context and context.fragment_ids_this_run else 'app')
   else:st.rerun()
  except ServiceFault as error:st.error(error.code+': '+error.message)
 usage=st.session_state[USAGE];st.caption('Chat provider attempts: '+str(usage['attempts'])+' | reported cost USD '+format(usage['reported_cost_usd'],'.6f')+' | no automatic retries')
 if st.session_state[HISTORY]:st.download_button('Download chat transcript',json.dumps({'scope':'isolated_synthetic_demo_chat','generated_utc':datetime.now(timezone.utc).isoformat(),'history':st.session_state[HISTORY]},ensure_ascii=False,indent=2),file_name='chainshield-admin-chat.json',mime='application/json')

BUBBLE_CSS = """
<style>
.st-key-chainshield_admin_chat_fab {
 position: fixed; bottom: 24px; right: 24px; z-index: 1000;
 width: auto !important; max-width: 72px !important;
}
.st-key-chainshield_admin_chat_fab [data-testid="stPopover"] > button {
 width: 62px; height: 62px; min-height: 62px; padding: 0;
 border-radius: 50%; border: 1px solid #397f84;
 background: linear-gradient(135deg,#173b53,#087e8b); color: white;
 box-shadow: 0 8px 26px rgba(23,59,83,.28);
}
.st-key-chainshield_admin_chat_fab [data-testid="stPopover"] > button p {display:none;}
.st-key-chainshield_admin_chat_fab [data-testid="stPopover"] > button [data-testid="stIconMaterial"] {font-size:28px;color:white;}
div[data-testid="stPopoverBody"]:has(.st-key-chainshield_admin_chat_panel) {
 width: min(520px,calc(100vw - 24px)) !important;
 max-width: calc(100vw - 24px) !important;
 max-height: min(82vh,800px); overflow-y: auto; overflow-x: hidden;
 border-radius: 18px; border: 1px solid #c5d8dd;
 box-shadow: 0 18px 50px rgba(23,59,83,.22); padding: 16px;
}
.st-key-chainshield_admin_chat_panel {width:100%;min-width:0;}
.st-key-chainshield_admin_chat_panel [data-testid="stDataFrame"] {max-width:100%;}
@media(max-width:600px) {
 .st-key-chainshield_admin_chat_fab {bottom:16px;right:16px;}
 div[data-testid="stPopoverBody"]:has(.st-key-chainshield_admin_chat_panel) {max-height:80vh;padding:12px;}
}
</style>
"""

@st.fragment
def render_bubble(runtime,root,config_getter):
 """Native popover across pages; fragment reruns do not rerun main investigation controls."""
 config=config_getter();authorize(st.session_state,config)
 st.markdown(BUBBLE_CSS,unsafe_allow_html=True)
 with st.container(key='chainshield_admin_chat_fab'):
  with st.popover('Ask ChainShield',icon=':material/chat:',help='Open the isolated admin chat',key='_admin_chat_popover'):
   with st.container(key='chainshield_admin_chat_panel'):
    render(runtime,root,config,compact=True)
