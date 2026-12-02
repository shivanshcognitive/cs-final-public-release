"""Bounded, session-only case history. Notes/links never alter saved model responses."""
from copy import deepcopy
from datetime import datetime,timezone
from uuid import uuid4
import json
from chainshield.knowledge.generation import finite_copy
from chainshield.services.types import ServiceFault
PRESETS={
 'Shipment delay review':{'description':'Compare historical model estimates for hypothetical shipping inputs. No disruption exposure is established.','shipment':True,'india':None,'crisis':None,'question':'What carrier checks support road transport planning?','budget':'250','actions':['CARRIER_CONFIRMATION']},
 'Flood relief readiness':{'description':'Independent shipment and synthetic flood signals, combined only as a hypothetical planning exercise.','shipment':True,'india':'Flood rescue volunteers need drinking water, food and medical supplies.','crisis':'Families displaced by flooding need temporary shelter.','question':'What should a humanitarian logistics assessment investigate before a response is planned?','hazard':'flood','budget':'750','actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW']},
 'Earthquake shelter triage':{'description':'Synthetic earthquake messages for separate dataset tasks; no event authenticity or shipment exposure is verified.','shipment':False,'india':'Earthquake rescue volunteers need medicine and supplies for injured people.','crisis':'Earthquake survivors need temporary shelter and medical assistance.','question':'What should logistics teams consider when planning distributions?','hazard':'earthquake','budget':'250','actions':['CARRIER_CONFIRMATION']},
 'Unrelated social post':{'description':'Inspect how screening and downstream tasks handle unrelated text without deleting the report.','shipment':False,'india':'Enjoying music and dinner with friends tonight.','crisis':'Looking forward to a relaxing weekend with friends.','question':None,'budget':'0','actions':['MONITOR']},
 'Unsupported hazard review':{'description':'Hurricane text must not be forced into the India-Nepal flood/earthquake type model. CrisisMMD remains a separate text task.','shipment':False,'india':'Hurricane winds damaged houses and families need emergency shelter.','crisis':'Families need shelter after hurricane winds damaged their homes.','question':'What logistics assessment guidance is available?','hazard':'hurricane','budget':'0','actions':['MONITOR']},
 'Budget shortfall':{'description':'INR 250 + INR 500 exceeds an INR 500 budget, even if scenario prerequisites are declared.','shipment':True,'india':'Flood rescue volunteers need food and clean water.','crisis':None,'question':'What carrier checks support road transport planning?','hazard':'flood','budget':'500','actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW']},
}
def now():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def new_book():return {'cases':{},'order':[]}
def bound_case(case):
    while len(json.dumps(case,allow_nan=False))>2000000 and len(case['records'])>1:case['records'].pop(0)
    if len(json.dumps(case,allow_nan=False))>2000000:raise ServiceFault('CASE_SIZE','Case exceeds the bounded session size')

def create_case(book,title,preset):
    if not isinstance(title,str) or not title.strip() or len(title.strip())>100 or preset not in PRESETS:raise ServiceFault('CASE_INPUT','Use a title of 1-100 characters and a supported demonstration')
    value=deepcopy(book)
    if len(value['cases'])>=6:raise ServiceFault('CASE_LIMIT','Six cases maximum; remove an unused case before adding another')
    identifier=uuid4().hex[:12];value['cases'][identifier]={'id':identifier,'title':title.strip(),'preset':preset,'synthetic':True,'created_at':now(),'records':[],'bookmarks':[],'notes':[],'events':[{'at':now(),'event':'Case created','detail':'Synthetic demonstration context; no verified linkage'}]};value['order'].append(identifier)
    return value,identifier

def record_result(book,identifier,kind,inputs,response,seconds):
    value=deepcopy(book);case=value['cases'][identifier]
    record={'id':uuid4().hex[:12],'kind':kind,'input_origin':'caller_supplied_unverified','created_at':now(),'inputs':finite_copy(inputs,maximum=250000),'response':finite_copy(response,maximum=750000),'seconds':float(seconds)}
    if not 0<=record['seconds']<86400:raise ServiceFault('CASE_DURATION','Invalid runtime duration')
    case['records'].append(record);case['records']=case['records'][-8:]
    while len(json.dumps(case,allow_nan=False))>2000000 and len(case['records'])>1:case['records'].pop(0)
    if len(json.dumps(case,allow_nan=False))>2000000:raise ServiceFault('CASE_SIZE','This result is too large for the bounded session case')
    case['events'].append({'at':now(),'event':'Analysis completed','detail':kind+' | '+str(response.get('status','unknown'))});case['events']=case['events'][-30:]
    bound_case(case)
    return value,record['id']

def bookmark(book,identifier,evidence):
    value=deepcopy(book);case=value['cases'][identifier];item=finite_copy(evidence,maximum=50000)
    if not isinstance(item,dict) or not isinstance(item.get('citation_id'),str) or not isinstance(item.get('text'),str):raise ServiceFault('CASE_EVIDENCE','Invalid evidence bookmark')
    key=(item['citation_id'],item.get('document_version'))
    if any((x['citation_id'],x.get('document_version'))==key for x in case['bookmarks']):return value
    if len(case['bookmarks'])>=20:raise ServiceFault('CASE_BOOKMARK_LIMIT','Twenty bookmarks maximum per case')
    case['bookmarks'].append(item);case['events'].append({'at':now(),'event':'Evidence bookmarked','detail':item['citation_id']});case['events']=case['events'][-30:]
    bound_case(case)
    return value

def add_note(book,identifier,text):
    if not isinstance(text,str) or not text.strip() or len(text)>2000:raise ServiceFault('CASE_NOTE','Use a nonempty note of at most 2,000 characters')
    value=deepcopy(book);case=value['cases'][identifier]
    if len(case['notes'])>=10:raise ServiceFault('CASE_NOTE_LIMIT','Ten notes maximum per case')
    case['notes'].append({'at':now(),'text':text.strip(),'origin':'user_supplied_review_note','verified_fact':False});case['events'].append({'at':now(),'event':'Review note added','detail':'User-supplied observation; model responses unchanged'});case['events']=case['events'][-30:]
    bound_case(case)
    return value

def delete_case(book,identifier):
    value=deepcopy(book)
    if len(value['cases'])<=1:raise ServiceFault('CASE_LAST','Keep at least one case; clear its results instead')
    del value['cases'][identifier];value['order'].remove(identifier)
    return value,value['order'][0]

def latest(case,kind):return next((x for x in reversed(case['records']) if x['kind']==kind),None)
def review_count(case):
    return sum(bool(x['response'].get('error')) or x['response'].get('status')!='ok' for x in case['records'])
