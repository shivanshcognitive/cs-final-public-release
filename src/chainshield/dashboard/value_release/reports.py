"""Business-facing in-memory reports; complete JSON is a separate audit download."""
from io import BytesIO
from pathlib import Path
import html,json
from xml.sax.saxutils import escape
from .workspace import shipment_brief,archive

def evidence_text(entry):
 value=entry['summary'];tool=entry['tool']
 if tool=='shipment':
  return '\n'.join('Order '+row['order_id']+': '+(f"{row['late_risk_probability']:.1%} historical late-risk estimate" if row.get('late_risk_probability') is not None else 'No probability returned')+'; '+str(row.get('review_state','Review required')).replace('_',' ')+'. Exposure remains unknown.' for row in value)
 if tool=='incident':
  return '\n'.join(row['dataset']+' / '+row['incident_id']+': '+', '.join(key.replace('_',' ')+' suggests '+str(item.get('suggested_class') or 'not assessed').replace('_',' ') for key,item in row['tasks'].items())+'. Event and shipment exposure are unverified.' for row in value)
 if tool=='knowledge':return value['coverage']+'\n'+'\n'.join(str(x['citation_id'])+': '+x['text'] for x in value['excerpts'])
 if tool.startswith('search_'):return str(value['total_matching'])+' matching historical records; returned IDs: '+', '.join(x['id'] for x in value['returned'])+'. '+value['coverage']
 bundle=value.get('requested_bundle') or {}
 lines=['Hypothetical response: '+('within constraints' if bundle.get('permitted') else 'requires changes')+'; assumed INR '+str(bundle.get('assumed_total_cost_inr','unavailable'))+'. No action executed.','Declared budget INR: '+str(value.get('budget_inr','Not recorded'))]
 for key,title in [('feasible_bundles','Feasible hypothetical alternatives'),('rejected_bundles','Rejected hypothetical bundles')]:
  if key not in value:lines.append(title+': not recorded in this historical summary.');continue
  lines.append(title+': '+('; '.join(', '.join(x.get('action_ids',[]))+' / assumed INR '+str(x.get('assumed_total_cost_inr'))+' / '+', '.join(x.get('reasons',[])) for x in value[key]) or 'None returned'))
 available=value.get('no_action_option_available');lines.append('No-action option: '+('available for review' if available is True else 'not available' if available is False else 'not recorded'))
 if value.get('alternatives_truncated'):lines.append('Bounded summary: first sixteen bundles per list; full service result retained in technical archive.')
 return '\n'.join(lines)

def sections(case):
 rows=[('Investigation overview',[('Investigation',case['id']),('Revision',str(case['revision'])),('Objective',case['objective'] or 'Operator-led investigation'),('Review stage',case['stage']),('Scope','Historical decision support; no external actions executed. HTML and Word preserve Unicode; PDF marks unsupported font characters as [U+XXXX].')]),('Shipment assessments',[]),('Incident assessments',[]),('Response feasibility',[]),('Agent findings and next steps',[]),('Operator review',[])]
 for key,response in case['shipment_results'].items():
  brief=shipment_brief(response);rows[1][1].append(('Order '+key,brief['headline']+'. '+brief['meaning']+' Next: '+brief['next']))
 for key,response in case['incident_results'].items():
  value=response.get('result') or {}
  for name,p in value.get('tasks',{}).items():rows[2][1].append((key+' / '+name,str(p.get('raw_label','Unavailable')).replace('_',' ')+'; '+str(p.get('status','Review required')).replace('_',' ')))
  rows[2][1].append(('Exposure','Message classification does not verify an event or prove shipment exposure.'))
 scenario=(case.get('scenario_result') or {}).get('result') or {};bundle=scenario.get('requested_bundle')
 if bundle:rows[3][1].extend([('Requested action bundle','Within declared constraints' if bundle['permitted'] else 'Does not meet declared constraints'),('Assumed cost INR',bundle['assumed_total_cost_inr']),('Reasons',', '.join(bundle['reasons'])),('Boundary','Illustrative costs and caller-supplied prerequisites, not a carrier quote or actual authorization.')])
 if scenario:
  rows[3][1].append(('Scenario alternatives and boundaries',evidence_text({'tool':'scenario','summary':scenario})))
 for mission in case['missions']:
  rows[4][1].append(('Objective',mission['objective']))
  for item in mission.get('findings',[]):rows[4][1].append(('Draft finding',item['text']+' ['+', '.join(item['evidence_ids'])+']'))
  for item in mission.get('next_steps',[]):rows[4][1].append(('Suggested next step',item))
  if mission.get('question'):rows[4][1].append(('Information needed',mission['question']))
  for entry in mission.get('evidence',[]):rows[4][1].append((entry['id']+' / '+entry['tool'],evidence_text(entry)))
  if mission.get('error'):rows[4][1].append(('Incomplete investigation',mission['error']['message']))
 rows[5][1].extend([('Note',x) for x in case['notes']]);rows[5][1].append(('Limitations','LLM drafts require semantic and operational review. Source-bound historical orders use the eighteen-feature temporal-backtest shipment estimator; incomplete operator inputs use the frozen two-feature fallback. These estimators have separate evaluation evidence. CrisisMMD humanitarian classification has limited measured performance. Historical partition tags are retained; browsing records is not new final testing.'))
 return rows

def build(case):
 rows=sections(case);parts=['<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\';base-uri \'none\';form-action \'none\'"><title>ChainShield investigation</title><style>body{max-width:1050px;margin:40px auto;font:16px/1.6 system-ui;color:#16314a;padding:20px}h1,h2{color:#087e8b}section{border-top:1px solid #ccd9df;padding:12px 0}dt{font-weight:bold}dd{margin:0 0 16px;white-space:pre-wrap;overflow-wrap:anywhere}</style></head><body><h1>ChainShield operational investigation</h1><p>Decision support / human review required / no actions executed</p>']
 for title,items in rows:
  parts.append('<section><h2>'+html.escape(title)+'</h2><dl>')
  for label,value in items:parts.append('<dt>'+html.escape(str(label))+'</dt><dd>'+html.escape(str(value))+'</dd>')
  parts.append('</dl></section>')
 parts.append('</body></html>')
 from docx import Document
 doc=Document();doc.add_heading('ChainShield operational investigation',0);doc.add_paragraph('Decision support. Human review required. No actions executed.')
 for title,items in rows:
  doc.add_heading(title,1)
  for label,value in items:
   paragraph=doc.add_paragraph();paragraph.add_run(str(label)+': ').bold=True;paragraph.add_run(str(value))
 word=BytesIO();doc.save(word)
 from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
 from reportlab.lib.styles import getSampleStyleSheet
 from reportlab.pdfbase import pdfmetrics
 from reportlab.pdfbase.ttfonts import TTFont
 import reportlab
 font='ReviewerVera'
 if font not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(font,str(Path(reportlab.__file__).parent/'fonts/Vera.ttf')))
 glyphs=pdfmetrics.getFont(font).face.charToGlyph
 def pdf_text(value):return ''.join(c if c in '\n\t\r' or ord(c) in glyphs else '[U+%04X]'%ord(c) for c in str(value))
 styles=getSampleStyleSheet()
 for style in styles.byName.values():style.fontName=font
 story=[Paragraph('ChainShield operational investigation',styles['Title'])]
 for title,items in rows:
  story.append(Paragraph(escape(title),styles['Heading2']))
  for label,value in items:
   text=pdf_text(str(label)+': '+str(value))
   for offset in range(0,len(text),1200):story.append(Paragraph(escape(text[offset:offset+1200]),styles['BodyText']))
   story.append(Spacer(1,6))
 pdf=BytesIO();SimpleDocTemplate(pdf,title='ChainShield operational investigation').build(story)
 return {'html':''.join(parts).encode('utf-8'),'docx':word.getvalue(),'pdf':pdf.getvalue()}
