"""Safe evidence rendering and state preservation for the isolated chat UI."""
from pathlib import Path
import unittest,sys
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.chat import page,presentation
from test_value_release_chat_isolation import AdminChatUI

class PresentationTests(unittest.TestCase):
 def test_escapes_model_user_and_table_content(self):
  attack='<img src=x onerror=alert(1)><script>alert(2)</script>'
  rendered=presentation.answer_html({'headline':attack,'text':attack,'table':[{attack:attack}],'reasons':[(attack,attack)],'facts':[attack],'open':[attack],'trace':[{'label':attack,'detail':attack,'status':attack}]},mode=attack)
  self.assertNotIn('<script',rendered);self.assertNotIn('<img',rendered);self.assertIn('&lt;script&gt;',rendered)
  self.assertNotIn('<script',presentation.user_html(attack))
 def test_passage_links_are_safe_and_text_is_escaped(self):
  rendered=presentation.answer_html({'quotes':[{'text':'<script>bad</script>','source':'javascript:alert(1)'},{'text':'Source passage','source':'https://example.org/guidance?a=1&b=2'}]})
  self.assertNotIn('href="javascript:',rendered);self.assertNotIn('<script>',rendered)
  self.assertIn('https://example.org/guidance?a=1&amp;b=2',rendered);self.assertIn('noopener noreferrer',rendered)
 def test_counts_and_details_use_recorded_evidence(self):
  rendered=presentation.answer_html({'text':'Findings','trace':[{'label':'Shipment','status':'ok','ms':8,'detail':'Saved model'},{'label':'Knowledge','status':'review_required','ms':None}], 'checks':[1,2],'open':['Carrier status unknown','Exposure unknown','Source applicability'], 'quotes':[{'text':'One','source':'LOG-01'},{'text':'Two','source':'LOG-02'}],'elapsed_ms':1234})
  for value in ['How I got this | 2 recorded steps','Still needs checking (3)','Related passages (2)','8 ms','1.2 s','1 of 2 recorded integrity checks held']:self.assertIn(value,rendered)
  self.assertNotIn('0 ms',rendered)
 def test_missing_timing_is_not_invented(self):
  rendered=presentation.answer_html({'trace':[{'label':'Recorded tool','status':'ok'}]})
  self.assertNotIn('Measured response time',rendered);self.assertNotIn(' ms',rendered)
  for value in [None,-1,float('nan'),float('inf'),'10']:self.assertIsNone(presentation.milliseconds(value))
 def test_greeting_has_valid_demo_examples(self):
  html=presentation.greeting_html()
  for text in ['Analyze all orders','1006','SIG-01']:self.assertIn(text,html)

class ChatPresentationUI(unittest.TestCase):
 def create(self):
  fixture=AdminChatUI('test_nonadmin_has_no_chat_menu_or_bubble');self.addCleanup(fixture.doCleanups)
  return fixture.create()
 def clean(self,at):self.assertEqual([str(x.message) for x in at.exception],[]);self.assertFalse(at.error)
 def test_settings_survive_switching_views_without_provider_calls(self):
  at=self.create();self.clean(at)
  at.button(key='_admin_chat_show_settings').click().run();self.clean(at)
  at.text_input(key='_admin_chat_model').set_value('test/model');at.text_input(key='_admin_chat_key_entry').set_value('private-chat-unit-key')
  next(x for x in at.button if x.label=='Use this model and key for chat only').click().run();self.clean(at)
  at.checkbox(key='_admin_chat_use_ai').check().run();at.checkbox(key='_admin_chat_consent').check().run();at.checkbox(key='_admin_chat_eligible').check().run()
  provider=at.session_state[page.PROVIDER]
  at.button(key='_admin_chat_show_conversation').click().run();self.clean(at)
  self.assertTrue(at.session_state['_admin_chat_use_ai']);self.assertTrue(at.session_state['_admin_chat_consent']);self.assertTrue(at.session_state[page.STATE]['eligible'])
  at.button(key='_admin_chat_show_settings').click().run();self.clean(at)
  self.assertTrue(at.checkbox(key='_admin_chat_use_ai').value);self.assertTrue(at.checkbox(key='_admin_chat_consent').value);self.assertTrue(at.checkbox(key='_admin_chat_eligible').value);self.assertEqual(provider.calls,0)
 def test_new_chat_preserves_main_case_provider_and_usage(self):
  at=self.create();main=deepcopy(at.session_state['_reviewer_case'])
  at.chat_input(key='_admin_chat_input').set_value('add order 1006 and SIG-01').run();self.clean(at)
  self.assertTrue(at.session_state[page.STATE]['selection'])
  at.button(key='_admin_chat_show_settings').click().run()
  at.text_input(key='_admin_chat_key_entry').set_value('private-chat-unit-key');next(x for x in at.button if x.label=='Use this model and key for chat only').click().run()
  provider=at.session_state[page.PROVIDER];provider.calls=7;provider.cost=.12
  at.checkbox(key='_admin_chat_eligible').check().run();at.button(key='_admin_chat_new').click().run();self.clean(at)
  self.assertEqual(at.session_state[page.HISTORY],[]);self.assertEqual(at.session_state[page.MEMORY],[]);self.assertEqual(at.session_state[page.STATE]['selection'],[]);self.assertFalse(at.session_state[page.STATE]['eligible'])
  self.assertEqual(at.session_state['_reviewer_case'],main);self.assertIs(at.session_state[page.PROVIDER],provider);self.assertEqual(provider.calls,7);self.assertEqual(provider.cost,.12);self.assertEqual(len(at.chat_input),1)
 def test_evidence_sections_render_from_retained_answer(self):
  at=self.create();at.session_state[page.HISTORY]=[{'role':'assistant','mode':'built-in','answer':{'text':'A retained finding','trace':[{'label':'Shipment','status':'ok','ms':4}],'open':['Confirm carrier status'],'quotes':[{'source':'LOG-01','text':'Passage'}]}}]
  at.run();self.clean(at);html=''.join(x.value for x in at.markdown)
  for label in ['How I got this','Still needs checking (1)','Related passages (1)']:self.assertIn(label,html)

if __name__=='__main__':unittest.main()
