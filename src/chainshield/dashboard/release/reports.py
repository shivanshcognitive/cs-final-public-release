"""In-memory portable reports; historical snapshots are never rerun or authenticated here."""
from io import BytesIO
from pathlib import Path
import json,html,math,threading
from .continuity import validate_package
from chainshield.services.types import ServiceFault
MAX_REPORT_CHARACTERS=1000000
_FONT_LOCK=threading.RLock()

def plain(value):
 text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,allow_nan=False)
 return ''.join(c if ord(c)>=32 or c in '\t\n\r' else '[U+%04X]'%ord(c) for c in text)

def flatten(value,path='payload'):
 stack=[(path,value)]
 while stack:
  key,item=stack.pop()
  if isinstance(item,dict) and item:stack.extend((key+'.'+str(k),v) for k,v in reversed(list(item.items())))
  elif isinstance(item,list) and item:stack.extend((key+'['+str(i)+']',v) for i,v in reversed(list(enumerate(item))))
  else:yield key,plain(item)

def sections(package,root):
 validate_package(package,root);p=package['payload'];source=p['source'];snap=p['snapshots'];revision=p['revision'];case=snap['case'];order=source['order_record']
 rows=[('Investigation record',[('Order',source['order_id']),('Source mode',source['mode']),('Revision',revision['number']),('Lineage',revision['lineage_id']),('Parent payload SHA-256',revision['parent_payload_sha256']),('Package created UTC',p['created_at']),('Payload SHA-256',package['integrity']['payload_sha256'])]),('Reading this report',[('Trust boundary','Portable history, not authenticated operational truth. Imported results must be rerun before use as current model findings.'),('Research boundary','Selected development/synthetic examples, not final-test evaluation or demonstrated disaster-to-shipment causality.'),('Review boundary','Recorded review stage and scenario approvals are historical user assumptions, not current authorization.'),('Text rendering','The JSON and Word/HTML retain Unicode. PDF represents unsupported font characters as [U+XXXX]. No report follows external links or embeds remote resources.')]),('Original source and prediction inputs',[(key,order.get(key,'Not supplied')) for key in ['order_id','original_order_date','shipping_mode','scheduled_shipping_days','destination','recorded_outcome','provenance']]),('Historical model findings',[]),('Signals and incident evidence',[]),('Agent execution and constraints',[]),('Review notes and continuity',[]),('Knowledge and written guidance',[])]
 shipment=snap['shipment'] or {};result=shipment.get('result') if isinstance(shipment.get('result'),dict) else {};risk=(result.get('details') or {}).get('late_risk_probability') if isinstance(result.get('details',{}),dict) else None
 rows[3][1].extend([('Service state',shipment.get('status','Not computed')),('Recorded raw prediction',result.get('raw_label')),('Recorded calibrated probabilities',result.get('calibrated_probabilities',{})),('Late-risk estimate',risk),('Review reasons',result.get('reason_codes',[])),('Freeze reference',p['runtime_evidence'].get('recorded_freeze_sha256')),('Interpretation','An estimated late-delivery probability is not confirmation of delay; incident context does not adjust this estimate.')])
 for sid,signal in source['signal_records'].items():
  response=snap['signals'].get(sid,{})
  rows[4][1].extend([(sid+' / dataset',signal.get('dataset')),(sid+' / original text',signal.get('text')),(sid+' / original source',signal.get('provenance',{})),(sid+' / historical model state',response.get('status','Not computed'))])
 if not source['signal_records']:rows[4][1].append(('Signals','No linked signals recorded in this investigation package.'))
 for index,mission in enumerate(snap['missions'],1):
  value=mission.get('result') if isinstance(mission.get('result'),dict) else {};rows[5][1].extend([('Mission '+str(index),value.get('mission','Unspecified historical mission')),('Recorded status',mission.get('status')),('Recorded briefing',value.get('briefing',[])),('Recorded next review actions',value.get('next_review_actions',[])),('Trace',value.get('agent_trace',[]))])
 if not snap['missions']:rows[5][1].append(('Missions','No executed mission snapshot was saved.'))
 rows[6][1].extend([('Historical review stage',case.get('stage')),('Historical association',case.get('association')),('User notes',case.get('notes',[])),('Pinned excerpts',case.get('pinned_evidence',[])),('Continuation rule','A fresh revision clears predictions, reviews, mission approval and scenario approval assumptions; original history remains in its imported archive.')])
 candidates=[('General guidance',snap['general_guidance']),('Standalone live guidance',snap['live_guidance'])]
 for index,mission in enumerate(snap['missions'],1):
  value=mission.get('result') if isinstance(mission.get('result'),dict) else {};execution=value.get('execution') or {};execution_result=execution.get('result') if isinstance(execution,dict) and isinstance(execution.get('result'),dict) else {};candidates.append(('Mission '+str(index)+' knowledge',execution_result.get('knowledge')))
 for label,response in candidates:
  if not isinstance(response,dict):continue
  value=response.get('result') if isinstance(response.get('result'),dict) else {};generation=value.get('generation') if isinstance(value.get('generation'),dict) else {};evidence=value.get('evidence',value.get('retrieved_guidance',{}).get('evidence',[]) if isinstance(value.get('retrieved_guidance'),dict) else [])
  rows[7][1].extend([(label+' / state',response.get('status')),(label+' / draft state',generation.get('state','Retrieval only')),(label+' / draft',generation.get('free_form_answer')),(label+' / excerpts and citations',evidence),(label+' / applicability','Citations and exact quotations do not establish complete semantic support, source freshness, event truth or shipment exposure.')])
 encoded=json.dumps(p,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2)
 rows.append(('Complete preserved payload appendix',[('Preserved JSON segment '+str(i//4000+1),encoded[i:i+4000]) for i in range(0,len(encoded),4000)]))
 total=sum(len(plain(k))+len(plain(v)) for _,pairs in rows for k,v in pairs)
 if total>MAX_REPORT_CHARACTERS:raise ServiceFault('REPORT_SIZE','Readable report exceeds the rendering limit; download the complete JSON package or export a smaller investigation. Nothing was silently truncated.')
 return rows

def html_report(package,root):
 rows=sections(package,root);parts=['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src \'none\'; base-uri \'none\'; form-action \'none\'"><title>ChainShield investigation report</title><style>body{max-width:1100px;margin:35px auto;padding:20px;font:15px/1.6 system-ui;color:#17324f}h1,h2{color:#176b87}table{border-collapse:collapse;width:100%;margin-bottom:25px}td{vertical-align:top;border:1px solid #ccd6df;padding:9px;white-space:pre-wrap;overflow-wrap:anywhere}td:first-child{width:28%;font-weight:bold}aside{background:#fff4db;padding:16px;border-left:5px solid #bf7659}@media print{h2{break-after:avoid}tr{break-inside:avoid}}</style></head><body><h1>ChainShield investigation report</h1><aside>Historical evidence / human review required / no external actions executed. A checksum is not an authenticity signature.</aside>']
 for title,pairs in rows:
  parts.append('<h2>'+html.escape(title)+'</h2><table>')
  for label,value in pairs:parts.append('<tr><td>'+html.escape(plain(label))+'</td><td>'+html.escape(plain(value))+'</td></tr>')
  parts.append('</table>')
 parts.append('</body></html>');return ''.join(parts).encode('utf-8')

def word_report(package,root):
 from docx import Document
 from docx.shared import Pt
 document=Document();document.core_properties.title='ChainShield investigation report';document.core_properties.author='ChainShield';document.add_heading('ChainShield investigation report',0);document.add_paragraph('Historical evidence. Human review required. No operational action executed. Checksum consistency is not authentication.')
 document.styles['Normal'].font.name='Calibri';document.styles['Normal'].font.size=Pt(10)
 for title,pairs in sections(package,root):
  document.add_heading(title,level=1)
  for label,value in pairs:
   paragraph=document.add_paragraph();paragraph.add_run(plain(label)+': ').bold=True;paragraph.add_run(plain(value))
 footer=document.sections[0].footer.paragraphs[0];footer.text='ChainShield | academic decision support | historical snapshots require review'
 stream=BytesIO();document.save(stream);return stream.getvalue()

def pdf_report(package,root):
 import reportlab
 from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
 from reportlab.lib.styles import getSampleStyleSheet
 from reportlab.pdfbase import pdfmetrics
 from reportlab.pdfbase.ttfonts import TTFont
 from reportlab.lib.pagesizes import A4
 with _FONT_LOCK:
  if 'ChainShieldVera' not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont('ChainShieldVera',str(Path(reportlab.__file__).parent/'fonts/Vera.ttf')))
 font=pdfmetrics.getFont('ChainShieldVera');glyphs=font.face.charToGlyph
 def printable(value):return ''.join(c if ord(c) in glyphs or c in '\n\r\t' else '[U+%04X]'%ord(c) for c in plain(value))
 styles=getSampleStyleSheet()
 for style in styles.byName.values():style.fontName='ChainShieldVera'
 styles['BodyText'].fontSize=8;styles['BodyText'].leading=11;styles['BodyText'].wordWrap='CJK';story=[Paragraph('ChainShield investigation report',styles['Title']),Paragraph('Historical evidence / human review required / no external actions executed.',styles['BodyText']),Spacer(1,12)]
 for title,pairs in sections(package,root):
  story.append(Paragraph(html.escape(title),styles['Heading1']))
  for label,value in pairs:
   text=printable(label)+': '+printable(value)
   for index in range(0,len(text),1500):story.append(Paragraph(html.escape(text[index:index+1500]).replace('\n','<br/>'),styles['BodyText']))
   story.append(Spacer(1,4))
 def footer(canvas,document):
  canvas.saveState();canvas.setFont('ChainShieldVera',8);canvas.drawString(35,22,'ChainShield | historical review record');canvas.drawRightString(A4[0]-35,22,str(document.page));canvas.restoreState()
 stream=BytesIO();SimpleDocTemplate(stream,pagesize=A4,rightMargin=35,leftMargin=35,topMargin=35,bottomMargin=38,title='ChainShield investigation report',author='ChainShield').build(story,onFirstPage=footer,onLaterPages=footer);return stream.getvalue()

def build_reports(package,root):return {'html':html_report(package,root),'pdf':pdf_report(package,root),'docx':word_report(package,root)}
