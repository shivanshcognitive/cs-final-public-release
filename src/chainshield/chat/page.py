"""Admin-only isolated chat over synthetic demo records; no shared investigation writes."""
from dataclasses import asdict
from datetime import datetime,timezone
import json
from time import perf_counter
import streamlit as st
from chainshield.services.types import ServiceFault
from chainshield.dashboard.release.session import require
from chainshield.dashboard.release.continuity import scan
from chainshield.dashboard.controller import safe_source_url
from .brain import Brain,Answer
from .agent import Agent
from .llm import Luna,MODEL
from .presentation import CSS,header_html,greeting_html,answer_html,user_html
STATE='_admin_chat_context';HISTORY='_admin_chat_history';MEMORY='_admin_chat_memory';PROVIDER='_admin_chat_provider';USAGE='_admin_chat_usage';VIEW='_admin_chat_view'

def authorize(state,config):
 identity=require(state,config,'read')
 if identity.account!='app_admin_01' or identity.role!='app_admin':
  raise ServiceFault('AUTH_FORBIDDEN','Ask ChainShield is restricted to app_admin_01 with the app_admin role')
 return identity

def initialize(state):
 state.setdefault(STATE,{'selection':[],'messages':[],'last_order':None,'eligible':False})
 state.setdefault(VIEW,'chat')
 state.setdefault(HISTORY,[]);state.setdefault(MEMORY,[]);state.setdefault(USAGE,{'attempts':0,'reported_cost_usd':0.0})

def clear_chat(state):
 state[HISTORY]=[];state[MEMORY]=[];state[VIEW]='chat'
 state.pop('_admin_chat_eligible',None)
 state.pop('_admin_chat_input',None)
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
 started=perf_counter()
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
 payload=asdict(result);payload['elapsed_ms']=round((perf_counter()-started)*1000,3)
 state[HISTORY]=(state[HISTORY]+[{'role':'user','text':text},{'role':'assistant','answer':payload,'mode':'agent' if use_ai else 'built-in'}])[-40:]
 return result

def render_answer(value,mode='built-in'):
 st.markdown(answer_html(value,mode),unsafe_allow_html=True)


def show_chat_view(view):
 st.session_state[VIEW]=view


def render_settings(runtime,root,config):
 st.caption('Synthetic demo: 24 older orders and demo messages. Separate from the main investigation; no external actions execute.')
 with st.expander('Demo scope and model details'):
  st.caption('Models and guidance services are reused. Synthetic orders use the frozen shipping-profile model, not the source-bound historical XGBoost estimator. Current application Response planning remains a separate workspace.')
 with st.expander('Chat model and private key',expanded=PROVIDER not in st.session_state):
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
 with st.expander('Chat options and selections'):
  context['eligible']=st.checkbox('I declare the synthetic demonstration inputs suitable for model inspection; this does not verify event truth or exposure',value=context.get('eligible',False),key='_admin_chat_eligible')
  st.write('Chat orders: '+(', '.join(context['selection']) or 'None selected'))
  st.write('Chat messages: '+(', '.join(context['messages']) or 'None selected'))
  st.checkbox('Use the separate chat model for submitted messages',key='_admin_chat_use_ai',disabled=PROVIDER not in st.session_state)
  st.checkbox('I confirm submitted chat text and demo tool results contain only public or synthetic information',key='_admin_chat_consent')
  st.caption('Without AI mode, deterministic request routing still runs the real saved services. New chat resets only chat history/selections. Recent display retains forty entries; this is not a request allowance.')
 if st.session_state[HISTORY]:
  st.download_button('Download chat transcript',json.dumps({'scope':'isolated_synthetic_demo_chat','generated_utc':datetime.now(timezone.utc).isoformat(),'history':st.session_state[HISTORY]},ensure_ascii=False,indent=2),file_name='chainshield-admin-chat.json',mime='application/json')


def render(runtime,root,config,*,compact=False):
 authorize(st.session_state,config);initialize(st.session_state)
 # Keep existing settings across a switch of the presentation-only view.
 for key in ('_admin_chat_model','_admin_chat_use_ai','_admin_chat_consent','_admin_chat_eligible'):
  if key in st.session_state:st.session_state[key]=st.session_state[key]
 st.markdown(header_html(),unsafe_allow_html=True)
 view=st.session_state[VIEW]
 with st.container(horizontal=True,key='chainshield_admin_chat_navigation'):
  st.button('Chat',key='_admin_chat_show_conversation',disabled=view=='chat',on_click=show_chat_view,args=('chat',))
  st.button('Settings',key='_admin_chat_show_settings',disabled=view=='settings',on_click=show_chat_view,args=('settings',))
  st.button('New chat',key='_admin_chat_new',on_click=lambda:clear_chat(st.session_state))
 if view=='settings':
  with st.container(height=400,border=False,key='chainshield_admin_chat_settings'):
   render_settings(runtime,root,config)
 else:
  with st.container(height=300 if compact else 500,border=False,autoscroll=True,key='chainshield_admin_chat_history'):
   if not st.session_state[HISTORY]:st.markdown(greeting_html(),unsafe_allow_html=True)
   for item in st.session_state[HISTORY]:
    if item['role']=='user':st.markdown(user_html(item['text']),unsafe_allow_html=True)
    else:
     render_answer(item['answer'],item.get('mode','built-in'))
  with st.container(key='chainshield_admin_chat_compose'):
   prompt=st.chat_input('Ask about the demo orders, messages or guidance',max_chars=1000,key='_admin_chat_input')
  if prompt:
   try:
    with st.spinner('Running chat tools...'):answer(st.session_state,config,runtime,root,prompt,use_ai=bool(st.session_state.get('_admin_chat_use_ai',False)),confirmed=bool(st.session_state.get('_admin_chat_consent',False)))
    if compact:
     from streamlit.runtime.scriptrunner import get_script_run_ctx
     context=get_script_run_ctx()
     st.rerun(scope='fragment' if context and context.fragment_ids_this_run else 'app')
    else:st.rerun()
   except ServiceFault as error:st.error(error.code+': '+error.message)
 with st.container(key='chainshield_admin_chat_footer'):
  usage=st.session_state[USAGE];st.caption('Chat provider attempts: '+str(usage['attempts'])+' | reported cost USD '+format(usage['reported_cost_usd'],'.6f'))

BUBBLE_CSS=CSS

@st.fragment
def render_bubble(runtime,root,config_getter):
 """Native popover with isolated fragment state and a compact responsive renderer."""
 config=config_getter();authorize(st.session_state,config)
 st.markdown(BUBBLE_CSS,unsafe_allow_html=True)
 with st.container(key='chainshield_admin_chat_fab'):
  with st.popover('Ask ChainShield',icon=':material/chat:',help='Open the isolated admin chat',key='_admin_chat_popover'):
   with st.container(key='chainshield_admin_chat_panel'):
    render(runtime,root,config,compact=True)
