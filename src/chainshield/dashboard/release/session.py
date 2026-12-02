"""Session-only credential lifecycle and bounded guidance calls; no persistence."""
from chainshield.services.types import ServiceFault
from chainshield.services.guidance import GuidanceService
from .auth import authorize
AUTH='_release_identity'
VAULT='_release_provider'
COUNT='_release_guidance_attempts'

def clear_key(state):
 provider=state.pop(VAULT,None)
 if provider is not None:provider.close()
 for key in ['_release_key_entry','_release_guidance_result']:
  state.pop(key,None)

def logout(state):
 for key in ('_reviewer_provider','_admin_chat_provider'):
  provider=state.pop(key,None)
  if provider is not None:provider.close()
 clear_key(state)
 for key in list(state):del state[key]

def require(state,config,permission,now=None):
 try:identity=authorize(state.get(AUTH),config,permission,now)
 except ServiceFault as error:
  if error.code in {'AUTH_REQUIRED','AUTH_REVOKED','AUTH_EXPIRED','AUTH_CONFIGURATION'}:logout(state)
  raise
 state[AUTH]=identity;return identity

def configure_key(state,config,root,key,knowledge,*,transport=None,now=None):
 require(state,config,'generate',now)
 if not isinstance(key,str) or not 16<=len(key)<=512 or any(ord(c)<33 or ord(c)>126 for c in key):raise ServiceFault('PROVIDER_KEY','Enter a valid private OpenRouter key')
 clear_key(state)
 state[VAULT]=GuidanceService.with_luna(root,key,enable_live=True,knowledge=knowledge,transport=transport)
 state.pop('_release_key_entry',None)

def guidance(state,config,root,question,knowledge,*,generate=False,confirmed=False,now=None):
 require(state,config,'generate' if generate else 'retrieve',now)
 if not isinstance(question,str) or not question.strip() or len(question)>2000:raise ServiceFault('INPUT_QUESTION','Enter a question of at most 2000 characters')
 if type(generate) is not bool or type(confirmed) is not bool:raise ServiceFault('INPUT_FLAGS','Explicit generation and consent flags required')
 if generate:
  if not confirmed:raise ServiceFault('PROVIDER_PUBLIC_INPUT_REQUIRED','Confirm the question contains only public or synthetic information')
  service=state.get(VAULT)
  if service is None:raise ServiceFault('PROVIDER_DISABLED','Configure your session key first')
  state[COUNT]=state.get(COUNT,0)+1
 else:service=GuidanceService(root,knowledge=knowledge)
 # Only the public question and retrieved public excerpts reach the provider.
 return service.answer(question,generate=generate,source_scope='operational_guidance',public_synthetic_input_confirmed=confirmed).to_dict()
