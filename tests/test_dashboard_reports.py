from pathlib import Path
from copy import deepcopy
from io import BytesIO
import json,unittest,zipfile
from html.parser import HTMLParser
from docx import Document
from pypdf import PdfReader
from chainshield.dashboard.release.reports import *
from chainshield.dashboard.release.continuity import make_package,sha
from test_dashboard_continuity import investigation,ROOT
class Tags(HTMLParser):
 def __init__(self):super().__init__();self.tags=[]
 def handle_starttag(self,tag,attrs):self.tags.append(tag)
class ReportTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  board,identifier=investigation();board['cases'][identifier]['notes'][0]['text']='Unicode Cafe \u00e9 / \u4e2d / \u2764 <script>alert(1)</script>';cls.package=make_package(ROOT,board,identifier);cls.files=build_reports(cls.package,ROOT)
 def test_three_complete_formats(self):self.assertEqual(set(self.files),{'html','pdf','docx'});self.assertTrue(all(len(value)>1000 for value in self.files.values()))
 def test_html_contains_integrity_source_and_model_sections(self):
  text=self.files['html'].decode();self.assertIn(self.package['integrity']['payload_sha256'],text);self.assertIn('Historical model findings',text);self.assertIn('Complete preserved payload appendix',text)
 def test_html_escapes_injected_markup_and_has_no_script(self):
  text=self.files['html'].decode();parser=Tags();parser.feed(text);self.assertNotIn('script',parser.tags);self.assertIn('&lt;script&gt;',text);self.assertIn('Content-Security-Policy',text)
 def test_html_is_self_contained(self):
  parser=Tags();parser.feed(self.files['html'].decode());self.assertNotIn('iframe',parser.tags);self.assertNotIn('img',parser.tags);self.assertNotIn('link',parser.tags)
 def test_word_reopens_with_unicode_and_appendix(self):
  document=Document(BytesIO(self.files['docx']));text='\n'.join(p.text for p in document.paragraphs);self.assertIn('\u4e2d',text);self.assertIn(self.package['integrity']['payload_sha256'],text);self.assertIn('Complete preserved payload appendix',text)
 def test_word_has_no_external_relationships(self):
  with zipfile.ZipFile(BytesIO(self.files['docx'])) as archive:
   for name in archive.namelist():
    if name.endswith('.rels'):self.assertNotIn(b'TargetMode="External"',archive.read(name))
 def test_pdf_reopens_and_has_extractable_content(self):
  pdf=PdfReader(BytesIO(self.files['pdf']));self.assertGreater(len(pdf.pages),1);text='\n'.join(page.extract_text() for page in pdf.pages);self.assertIn('Historical model findings',text);self.assertIn('Complete preserved payload appendix',text);self.assertIn('[U+4E2D]',text)
 def test_render_does_not_mutate_payload(self):
  before=deepcopy(self.package);html_report(self.package,ROOT);self.assertEqual(before,self.package)
 def test_tampered_input_cannot_be_rendered(self):
  package=deepcopy(self.package);package['payload']['created_at']='forged'
  with self.assertRaises(ServiceFault):html_report(package,ROOT)
 def test_large_report_is_rejected_not_silently_truncated(self):
  package=deepcopy(self.package);package['payload']['snapshots']['case']['notes']=[{'text':'x'*180000} for _ in range(6)];package['integrity']['payload_sha256']=sha(package['payload'])
  with self.assertRaises(ServiceFault) as caught:html_report(package,ROOT)
  self.assertEqual(caught.exception.code,'REPORT_SIZE')
