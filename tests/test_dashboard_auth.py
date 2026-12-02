from copy import deepcopy
import unittest
from chainshield.dashboard.release.auth import *
from chainshield.services.types import ServiceFault
HASH=password_hash('Test-only password 123',salt='ab'*16)
def config(role='operations_supervisor'):
 return {'accounts':{'operations_supervisor_01':{'password_hash':HASH,'role':role,'enabled':True}}}
class AuthTests(unittest.TestCase):
 def identity(self,role='operations_supervisor'):return LoginLimiter().authenticate(config(role),'operations_supervisor_01','Test-only password 123',now=100)
 def test_hash_verifies_and_does_not_contain_password(self):self.assertTrue(verify('Test-only password 123',HASH));self.assertNotIn('Test-only',HASH)
 def test_hash_salts_are_distinct(self):self.assertNotEqual(password_hash('Test-only password 123'),password_hash('Test-only password 123'))
 def test_wrong_password_rejected(self):self.assertFalse(verify('wrong',HASH))
 def test_malformed_hash_rejected(self):self.assertFalse(verify('x','bad'))
 def test_short_password_rejected(self):
  with self.assertRaises(ValueError):password_hash('short')
 def test_unknown_account_does_not_authenticate(self):
  with self.assertRaises(ServiceFault):LoginLimiter().authenticate(config(),'app_admin_01','Test-only password 123',now=100)
 def test_username_cannot_assign_role(self):self.assertEqual(self.identity('academic_reviewer').role,'academic_reviewer')
 def test_disabled_account_rejected(self):
  c=config();c['accounts']['operations_supervisor_01']['enabled']=False
  with self.assertRaises(ServiceFault):LoginLimiter().authenticate(c,'operations_supervisor_01','Test-only password 123',now=100)
 def test_password_change_revokes_session(self):
  c=config();i=self.identity();c['accounts']['operations_supervisor_01']['password_hash']=password_hash('replacement password 123')
  with self.assertRaises(ServiceFault):authorize(i,c,'read',now=101)
 def test_role_change_revokes_session(self):
  c=config();i=self.identity();c['accounts']['operations_supervisor_01']['role']='academic_reviewer'
  with self.assertRaises(ServiceFault):authorize(i,c,'read',now=101)
 def test_idle_expiry(self):
  with self.assertRaises(ServiceFault):authorize(self.identity(),config(),'read',now=1900)
 def test_absolute_expiry_even_with_recent_activity(self):
  i=self.identity();i=Identity(i.account,i.role,100,14490,i.configuration_sha256,i.nonce)
  with self.assertRaises(ServiceFault):authorize(i,config(),'read',now=14500)
 def test_activity_refreshes_idle_timestamp(self):self.assertEqual(authorize(self.identity(),config(),'read',now=200).last_seen,200)
 def test_reviewer_cannot_generate(self):
  with self.assertRaises(ServiceFault):authorize(self.identity('academic_reviewer'),config('academic_reviewer'),'generate',now=101)
 def test_role_matrix_is_explicit(self):self.assertNotIn('review',ROLES['shipment_analyst']);self.assertIn('review',ROLES['operations_supervisor']);self.assertNotIn('planning',ROLES['incident_analyst'])
 def test_throttles_and_recovers_after_window(self):
  limiter=LoginLimiter()
  for _ in range(5):
   with self.assertRaises(ServiceFault):limiter.authenticate(config(),'operations_supervisor_01','wrong',now=100)
  with self.assertRaises(ServiceFault) as caught:limiter.authenticate(config(),'operations_supervisor_01','Test-only password 123',now=101)
  self.assertEqual(caught.exception.code,'AUTH_THROTTLED');self.assertTrue(limiter.authenticate(config(),'operations_supervisor_01','Test-only password 123',now=1001))
 def test_unknown_account_bucket_is_bounded(self):
  limiter=LoginLimiter()
  for n in range(12):
   with self.assertRaises(ServiceFault):limiter.authenticate(config(),str(n),'wrong',now=100)
  self.assertEqual(len(limiter.buckets),1)
 def test_plaintext_or_unknown_role_configuration_fails_closed(self):
  for field,value in [('password_hash','plaintext'),('role','god'),('enabled','true')]:
   c=config();c['accounts']['operations_supervisor_01'][field]=value
   with self.assertRaises(ServiceFault):accounts(c)

 def test_release_policy_matches_enforced_controls(self):
  from pathlib import Path
  self.assertEqual(load_release_policy(Path(__file__).resolve().parents[1])['idle_seconds'],1800)
 def test_release_policy_drift_fails_closed(self):
  from pathlib import Path
  from unittest.mock import patch
  with patch.object(Path,'read_text',return_value='{"idle_seconds":999999}'):
   with self.assertRaises(ServiceFault):load_release_policy(Path.cwd())
