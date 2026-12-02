"""Order-scoped inspection and explicit hypothetical associations; no inference or matching."""
from copy import deepcopy
from chainshield.services.types import ServiceFault
from ..v3.operations import set_links
SCOPES=('Associated with this order','Incident library')
CURSORS='_release_message_views'

def selected_signals(board,order_id):
 if order_id not in board['cases']:raise ServiceFault('CONTEXT_ORDER','Select an existing source order')
 known={row['signal_id']:row for row in board['signals']}
 return {known[sid]['dataset']:sid for sid in board['cases'][order_id]['linked_signals']}

def context_key(board,order_id):
 selected_signals(board,order_id);revision=board.get('_continuity',{}).get(order_id,{})
 return '|'.join([board['source_mode'],board['manifest_sha256'],order_id,revision.get('lineage_id','session'),str(revision.get('number',0))])

def message_options(board,order_id,scope):
 if scope not in SCOPES:raise ServiceFault('CONTEXT_SCOPE','Unsupported message scope')
 selected_signals(board,order_id)
 return board['cases'][order_id]['linked_signals'][:] if scope==SCOPES[0] else [row['signal_id'] for row in board['signals']]

def inspection(state,board,order_id,scope=None):
 saved=state.get(CURSORS,{}).get(context_key(board,order_id),{});scope=scope if scope is not None else saved.get('scope',SCOPES[0] if board['cases'][order_id]['linked_signals'] else SCOPES[1]);options=message_options(board,order_id,scope);choice=saved.get('selections',{}).get(scope)
 if choice not in options:choice=options[0] if scope==SCOPES[0] and options else None
 return scope,choice

def remember(state,board,order_id,scope,signal_id=None):
 options=message_options(board,order_id,scope)
 if signal_id is not None and signal_id not in options:raise ServiceFault('CONTEXT_MESSAGE','Message is not available in this order view')
 values=deepcopy(state.get(CURSORS,{}));key=context_key(board,order_id);saved=values.pop(key,{});saved['scope']=scope;saved.setdefault('selections',{})[scope]=signal_id;values[key]=saved
 while len(values)>128:values.pop(next(iter(values)))
 state[CURSORS]=values

def associate(board,order_id,signal_id,*,remove=False):
 current=selected_signals(board,order_id);known={row['signal_id']:row for row in board['signals']}
 if signal_id not in known:raise ServiceFault('CONTEXT_MESSAGE','Choose an existing message')
 dataset=known[signal_id]['dataset']
 if remove:
  if current.get(dataset)!=signal_id:return deepcopy(board)
  current.pop(dataset)
 else:current[dataset]=signal_id
 return replace_associations(board,order_id,list(current.values()))

def replace_associations(board,order_id,ids):
 selected_signals(board,order_id);value=set_links(board,order_id,ids,'hypothetical')
 if value['cases'][order_id]['context_revision']!=board['cases'][order_id]['context_revision']:
  value['cases'][order_id]['stage']='Investigating';value['cases'][order_id]['planning']=None
 return value

def order_picker_rows(board):
    """Surface each actual feature profile once, then retain all remaining source records."""
    representatives=[];remaining=[];seen=set()
    for row in board['shipments']:
        profile=(row['shipping_mode'],float(row['scheduled_shipping_days']))
        if profile in seen:remaining.append(row)
        else:seen.add(profile);representatives.append(row)
    return representatives+remaining
