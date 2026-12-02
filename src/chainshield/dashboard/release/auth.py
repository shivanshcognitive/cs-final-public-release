"""Fixed-account authentication; configuration is trusted, imports/UI cannot grant roles."""
from dataclasses import dataclass
from hashlib import pbkdf2_hmac,sha256
from hmac import compare_digest
from secrets import token_hex
from threading import RLock
import json,time,re
from chainshield.services.types import ServiceFault
ROLES={
 'shipment_analyst':frozenset({'read','analyze','compare','shipment','audit','retrieve','generate','pin'}),
 'incident_analyst':frozenset({'read','analyze','triage','audit','retrieve','generate','pin'}),
 'operations_planner':frozenset({'read','analyze','compare','shipment','triage','planning','audit','retrieve','generate','pin'}),
 'operations_supervisor':frozenset({'read','analyze','compare','shipment','triage','planning','audit','retrieve','generate','pin','review'}),
 'academic_reviewer':frozenset({'read','retrieve'}),
 'app_admin':frozenset({'read','analyze','compare','shipment','triage','planning','audit','retrieve','generate','pin','review'})}
ACCOUNTS=('shipment_analyst_01','incident_analyst_01','operations_planner_01','operations_supervisor_01','academic_reviewer_01','app_admin_01')
MISSION_PERMISSION={'Shipment investigation':'shipment','Signal triage':'triage','Response feasibility':'planning','Prediction audit':'audit'}
ITERATIONS=600000
DUMMY='pbkdf2_sha256$600000$'+'00'*16+'$'+'00'*32

def password_hash(password,salt=None):
 if not isinstance(password,str) or not 12<=len(password)<=256:raise ValueError('Use a password between 12 and 256 characters')
 salt=token_hex(16) if salt is None else salt
 return 'pbkdf2_sha256$'+str(ITERATIONS)+'$'+salt+'$'+pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),ITERATIONS).hex()

def valid_hash(value):
 return isinstance(value,str) and re.fullmatch(r'pbkdf2_sha256\$600000\$[0-9a-f]{32}\$[0-9a-f]{64}',value) is not None

def verify(password,encoded):
 if not valid_hash(encoded) or not isinstance(password,str) or len(password)>256:return False
 _,iterations,salt,expected=encoded.split('$')
 actual=pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(iterations)).hex()
 return compare_digest(actual,expected)

def accounts(config):
 try:
  raw=dict(config['accounts']);result={}
  if not raw or set(raw)-set(ACCOUNTS):raise ValueError()
  for name,entry in raw.items():
   item=dict(entry)
   if set(item)!={'password_hash','role','enabled'} or not valid_hash(item['password_hash']) or item['role'] not in ROLES or type(item['enabled']) is not bool:raise ValueError()
   result[name]=item
  return result
 except Exception:raise ServiceFault('AUTH_CONFIGURATION','Account configuration unavailable or invalid') from None

def fingerprint(entry):return sha256(json.dumps(entry,sort_keys=True).encode()).hexdigest()

@dataclass(frozen=True)
class Identity:
 account:str
 role:str
 issued:float
 last_seen:float
 configuration_sha256:str
 nonce:str

class LoginLimiter:
 """Process-local bounded account buckets, never passwords or provider credentials."""
 def __init__(self):self.lock=RLock();self.buckets={}
 def authenticate(self,config,name,password,now=None):
  now=time.monotonic() if now is None else now;entries=accounts(config);bucket=name if name in ACCOUNTS else '_unknown'
  with self.lock:
   attempts=[t for t in self.buckets.get(bucket,[]) if 0<=now-t<900];self.buckets[bucket]=attempts
   if len(attempts)>=5:raise ServiceFault('AUTH_THROTTLED','Login temporarily unavailable; wait before trying again')
   entry=entries.get(name);correct=verify(password,entry['password_hash'] if entry else DUMMY)
   if not correct or not entry or not entry['enabled']:
    attempts.append(now);raise ServiceFault('AUTH_INVALID','Account or password was not accepted')
   self.buckets.pop(bucket,None)
  return Identity(name,entry['role'],now,now,fingerprint(entry),token_hex(16))

def authorize(identity,config,permission,now=None):
 now=time.monotonic() if now is None else now
 if not isinstance(identity,Identity):raise ServiceFault('AUTH_REQUIRED','Sign in before continuing')
 entry=accounts(config).get(identity.account)
 if not entry or not entry['enabled'] or fingerprint(entry)!=identity.configuration_sha256:raise ServiceFault('AUTH_REVOKED','Account configuration changed; sign in again')
 if now<identity.last_seen or now-identity.last_seen>=1800 or now-identity.issued>=14400:raise ServiceFault('AUTH_EXPIRED','Session expired; sign in again')
 if permission not in ROLES[entry['role']]:raise ServiceFault('AUTH_FORBIDDEN','This role cannot perform the requested action')
 return Identity(identity.account,identity.role,identity.issued,now,identity.configuration_sha256,identity.nonce)

def load_release_policy(root):
 from pathlib import Path
 expected={'schema_version':1,'stage':'release_candidate_not_hosted_accepted','idle_seconds':1800,'absolute_seconds':14400,'failed_attempts':5,'failure_window_seconds':900,'max_guidance_attempts':None,'provider':'existing_luna_service','credential_store':'streamlit_secrets','account_ids':list(ACCOUNTS)}
 try:value=json.loads((Path(root)/'configs/deployment/dashboard.release.v1.json').read_text(encoding='utf-8'))
 except Exception:raise ServiceFault('RELEASE_CONFIGURATION','Release policy unavailable') from None
 if value!=expected or any(type(value.get(k)) is not type(v) for k,v in expected.items()):raise ServiceFault('RELEASE_CONFIGURATION','Release policy differs from the tested controls')
 return value
