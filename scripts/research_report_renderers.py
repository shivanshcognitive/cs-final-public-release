"""Offline HTML, Word and PDF renderers for evidence-rich research documents."""
from pathlib import Path
from xml.etree.ElementTree import Element,SubElement,tostring,fromstring
from zipfile import ZipFile,ZIP_DEFLATED
import base64,hashlib,html,json,re,textwrap,math
import numpy as np
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle
from functools import lru_cache
W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A="http://schemas.openxmlformats.org/drawingml/2006/main"
PIC="http://schemas.openxmlformats.org/drawingml/2006/picture"
NS=lambda x:"{"+W+"}"+x
def val(x):
 if x is None:return "Not recorded / not applicable"
 if isinstance(x,bool):return "Yes" if x else "No"
 if isinstance(x,float):
  if not math.isfinite(x):return "Not finite"
  return f"{x:.5f}" if abs(x)<10 else f"{x:,.3f}"
 if isinstance(x,(dict,list)):return json.dumps(x,ensure_ascii=True)
 return str(x)
class Report:
 def __init__(self,key,title,subtitle):
  self.key,self.title,self.subtitle=key,title,subtitle;self.blocks=[];self.figures=0
 def h(self,title,level=1):self.blocks.append({"kind":"heading","text":title,"level":level});return self
 def p(self,text,source=None):self.blocks.append({"kind":"paragraph","text":str(text),"source":source});return self
 def table(self,title,headers,rows,source=None):
  self.blocks.append({"kind":"table","title":title,"headers":list(headers),"rows":[[val(c) for c in row] for row in rows],"source":source});return self
 def figure(self,path,caption,source=None):
  self.figures+=1;self.blocks.append({"kind":"figure","path":str(path),"caption":f"Figure {self.figures}. "+caption,"source":source});return self
 def code(self,title,value,source=None):self.blocks.append({"kind":"code","title":title,"text":value if isinstance(value,str) else json.dumps(value,indent=2,ensure_ascii=True),"source":source});return self
 def html(self,path):
  toc=[];parts=[];n=0
  for b in self.blocks:
   kind=b["kind"];src=html.escape(b.get("source") or "")
   if kind=="heading":
    n+=1;anchor=f"section-{n}";toc.append(f'<a class="level-{b["level"]}" href="#{anchor}">{html.escape(b["text"])}</a>')
    parts.append(f'<section class="block"><h{min(3,b["level"]+1)} id="{anchor}">{html.escape(b["text"])}</h{min(3,b["level"]+1)}></section>')
   elif kind=="paragraph":parts.append('<section class="block prose"><p>'+html.escape(b["text"])+'</p>'+('<p class="source">'+src+'</p>' if src else '')+'</section>')
   elif kind=="table":
    head=''.join('<th>'+html.escape(v)+'</th>' for v in b["headers"])
    rows=''.join('<tr>'+''.join('<td>'+html.escape(c)+'</td>' for c in row)+'</tr>' for row in b["rows"])
    parts.append('<section class="block"><h4>'+html.escape(b["title"])+'</h4><div class="table-wrap"><table><thead><tr>'+head+'</tr></thead><tbody>'+rows+'</tbody></table></div><p class="source">'+src+'</p></section>')
   elif kind=="figure":
    p=Path(b["path"]);encoded=base64.b64encode(p.read_bytes()).decode()
    parts.append('<figure class="block"><a href="data:image/png;base64,'+encoded+'" target="_blank"><img loading="lazy" src="data:image/png;base64,'+encoded+'" alt="'+html.escape(b["caption"],quote=True)+'"></a><figcaption>'+html.escape(b["caption"])+'</figcaption><p class="source">'+src+'</p></figure>')
   else:parts.append('<section class="block"><details><summary>'+html.escape(b["title"])+'</summary><pre>'+html.escape(b["text"])+'</pre></details><p class="source">'+src+'</p></section>')
  style="""*{box-sizing:border-box}body{margin:0;background:#eef3f8;color:#1b2d43;font:16px/1.65 system-ui,sans-serif}header{background:linear-gradient(120deg,#102e49,#176d86);color:white;padding:42px 5vw}h1{font-size:2.3rem;line-height:1.2;max-width:1000px}header p{max-width:1000px}nav{position:fixed;left:0;top:0;width:270px;height:100vh;overflow:auto;background:#112a40;color:white;padding:22px;z-index:2}nav a{display:block;color:#d6e8f4;font-size:12px;text-decoration:none;padding:5px 0;border-bottom:1px solid #294359}nav .level-2{padding-left:10px;color:#a9cbdc}nav input{width:100%;padding:10px;border-radius:6px;border:0;margin:10px 0}header,main{margin-left:270px}main{max-width:1450px;padding:25px 4vw 80px}.block{background:white;padding:18px 24px;margin:16px 0;border:1px solid #dfe6ee;border-radius:9px;box-shadow:0 3px 10px #163b6010}h2{color:#133d5b;font-size:1.7rem}h3{color:#176d86}h4{margin:0 0 12px}.table-wrap{overflow:auto;max-height:850px}table{border-collapse:collapse;width:100%;font-size:12px}th{background:#163d60;color:white;position:sticky;top:0;text-align:left}td,th{padding:9px;border:1px solid #d7e1eb;vertical-align:top;overflow-wrap:anywhere}tr:nth-child(even){background:#f2f6fa}figure img{max-width:100%;height:auto;border-radius:5px}figcaption{font-size:13px;font-weight:600;margin-top:10px}.source{font:11px/1.5 ui-monospace,monospace;color:#536b82;overflow-wrap:anywhere}pre{font:11px/1.55 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6fa;padding:16px}summary{cursor:pointer;font-weight:600}.prose p:first-child{white-space:pre-line}.badge{display:inline-block;border:1px solid #a7d8e5;border-radius:20px;padding:4px 12px;margin:4px}button{padding:8px;border:0;border-radius:4px;cursor:pointer}@media(max-width:950px){nav{position:relative;width:100%;height:auto;max-height:280px}header,main{margin-left:0}}@media print{nav{display:none}header,main{margin-left:0}body{background:white}.block{box-shadow:none;break-inside:avoid}.table-wrap{max-height:none}details{display:block}details>*{display:block}header{color:#123;background:white;padding:10px}main{padding:0}img{max-height:85vh}}"""
  script="""const q=document.querySelector('#search');q.addEventListener('input',()=>{const s=q.value.toLowerCase().trim();document.querySelectorAll('main .block').forEach(e=>{e.style.display=!s||e.textContent.toLowerCase().includes(s)?'':'none'});});function expandAll(){document.querySelectorAll('details').forEach(e=>e.open=true)}"""
  document='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+html.escape(self.title)+'</title><style>'+style+'</style><nav><strong>ChainShield research evidence</strong><input id="search" placeholder="Filter report sections"><button onclick="expandAll()">Expand evidence</button><button onclick="window.print()">Print</button>'+''.join(toc)+'</nav><header><span class="badge">Local recorded research</span><span class="badge">No new model fitting</span><h1>'+html.escape(self.title)+'</h1><p>'+html.escape(self.subtitle)+'</p></header><main>'+''.join(parts)+'</main><script>'+script+'</script></html>'
  Path(path).write_text(document,encoding="utf-8")
 def docx(self,path):
  doc=Element(NS("document"));body=SubElement(doc,NS("body"));media={};relationships=[];image_index=0
  def p(text,style="Normal"):
   node=SubElement(body,NS("p"));props=SubElement(node,NS("pPr"));SubElement(props,NS("pStyle"),{NS("val"):style})
   if style.startswith("Heading"):SubElement(props,NS("keepNext"))
   for index,line in enumerate(str(text).splitlines() or [""]):
    if index:SubElement(SubElement(node,NS("r")),NS("br"))
    SubElement(SubElement(node,NS("r")),NS("t")).text=line
   return node
  def source(b):
   if b.get("source"):p("Evidence: "+b["source"],"Source")
  p(self.title,"Title");p(self.subtitle,"Subtitle");p("Generated from audited project-2 artifacts. This report does not run or tune models.","Source")
  for b in self.blocks:
   kind=b["kind"]
   if kind=="heading":p(b["text"],"Heading"+str(min(3,b["level"])))
   elif kind=="paragraph":p(b["text"]);source(b)
   elif kind=="code":p(b["title"],"Heading3");p(b["text"],"Code");source(b)
   elif kind=="table":
    p(b["title"],"Heading3")
    t=SubElement(body,NS("tbl"));props=SubElement(t,NS("tblPr"));SubElement(props,NS("tblStyle"),{NS("val"):"TableGrid"})
    SubElement(props,NS("tblW"),{NS("w"):"9800",NS("type"):"dxa"})
    count=max(1,len(b["headers"]))
    for idx,row in enumerate([b["headers"]]+b["rows"]):
     tr=SubElement(t,NS("tr"));pr=SubElement(tr,NS("trPr"));SubElement(pr,NS("cantSplit"))
     if idx==0:SubElement(pr,NS("tblHeader"))
     for value in row:
      tc=SubElement(tr,NS("tc"));tcpr=SubElement(tc,NS("tcPr"));SubElement(tcpr,NS("tcW"),{NS("w"):str(9800//count),NS("type"):"dxa"})
      if idx==0:SubElement(tcpr,NS("shd"),{NS("fill"):"163D60"})
      pa=SubElement(tc,NS("p"));rp=SubElement(pa,NS("pPr"));SubElement(rp,NS("pStyle"),{NS("val"):"TableText"})
      run=SubElement(pa,NS("r"));rpr=SubElement(run,NS("rPr"))
      if idx==0:SubElement(rpr,NS("b"));SubElement(rpr,NS("color"),{NS("val"):"FFFFFF"})
      SubElement(run,NS("t")).text=str(value)
    source(b)
   elif kind=="figure":
    image_index+=1;image_path=Path(b["path"]);data=image_path.read_bytes();key=hashlib.sha256(data).hexdigest()
    if key not in media:
     filename=f"image{len(media)+1}.png";rid=f"image{len(media)+1}";media[key]=(filename,data,rid);relationships.append((rid,"http://schemas.openxmlformats.org/officeDocument/2006/relationships/image","media/"+filename))
    filename,data,rid=media[key]
    with Image.open(image_path) as im:width,height=im.size
    inches=6.6;height_inches=inches*height/width
    if height_inches>7.9:inches*=7.9/height_inches;height_inches=7.9
    cx,cy=int(inches*914400),int(height_inches*914400)
    para=p("","Image");drawing=SubElement(SubElement(para,NS("r")),NS("drawing"));inline=SubElement(drawing,"{"+WP+"}inline")
    SubElement(inline,"{"+WP+"}extent",cx=str(cx),cy=str(cy));SubElement(inline,"{"+WP+"}docPr",id=str(image_index),name=b["caption"][:100],descr=b["caption"])
    graphic=SubElement(inline,"{"+A+"}graphic");gd=SubElement(graphic,"{"+A+"}graphicData",uri=PIC);pic=SubElement(gd,"{"+PIC+"}pic")
    nv=SubElement(pic,"{"+PIC+"}nvPicPr");SubElement(nv,"{"+PIC+"}cNvPr",id=str(image_index),name=filename);SubElement(nv,"{"+PIC+"}cNvPicPr")
    fill=SubElement(pic,"{"+PIC+"}blipFill");SubElement(fill,"{"+A+"}blip",{"{"+R+"}embed":rid});SubElement(SubElement(fill,"{"+A+"}stretch"),"{"+A+"}fillRect")
    shape=SubElement(pic,"{"+PIC+"}spPr");xf=SubElement(shape,"{"+A+"}xfrm");SubElement(xf,"{"+A+"}off",x="0",y="0");SubElement(xf,"{"+A+"}ext",cx=str(cx),cy=str(cy));SubElement(SubElement(shape,"{"+A+"}prstGeom",prst="rect"),"{"+A+"}avLst")
    p(b["caption"],"Caption");source(b)
  sect=SubElement(body,NS("sectPr"));SubElement(sect,NS("pgSz"),{NS("w"):"11906",NS("h"):"16838"});SubElement(sect,NS("pgMar"),{NS("top"):"1000",NS("bottom"):"1000",NS("left"):"1000",NS("right"):"1000"})
  sect.insert(0,Element(NS("footerReference"),{NS("type"):"default","{"+R+"}id":"footer"}))
  footer=Element(NS("ftr"));pa=SubElement(footer,NS("p"));SubElement(SubElement(pa,NS("r")),NS("t")).text="ChainShield research evidence | Page ";SubElement(pa,NS("fldSimple"),{NS("instr"):"PAGE"})
  styles=Element(NS("styles"))
  for name,size in [("Normal",20),("Title",36),("Subtitle",24),("Heading1",28),("Heading2",24),("Heading3",21),("TableText",16),("Code",15),("Source",15),("Caption",18),("Image",20)]:
   st=SubElement(styles,NS("style"),{NS("type"):"paragraph",NS("styleId"):name});SubElement(st,NS("name"),{NS("val"):name})
   rp=SubElement(st,NS("rPr"));font="Consolas" if name=="Code" else "Calibri";SubElement(rp,NS("rFonts"),{NS("ascii"):font,NS("hAnsi"):font});SubElement(rp,NS("sz"),{NS("val"):str(size)})
   pr=SubElement(st,NS("pPr"));SubElement(pr,NS("spacing"),{NS("after"):"100"})
   if name.startswith("Heading") or name=="Title":SubElement(rp,NS("b"));SubElement(rp,NS("color"),{NS("val"):"163D60"});SubElement(pr,NS("keepNext"))
   if name in ("Source","Caption"):SubElement(rp,NS("color"),{NS("val"):"536B82"})
   if name=="Image":SubElement(pr,NS("keepNext"))
  st=SubElement(styles,NS("style"),{NS("type"):"table",NS("styleId"):"TableGrid"});SubElement(st,NS("name"),{NS("val"):"Table Grid"});borders=SubElement(SubElement(st,NS("tblPr")),NS("tblBorders"))
  for edge in ("top","left","bottom","right","insideH","insideV"):SubElement(borders,NS(edge),{NS("val"):"single",NS("sz"):"4",NS("color"):"CAD7E2"})
  content='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/word/footer.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/></Types>'
  relroot='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="main" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
  rels=Element("{http://schemas.openxmlformats.org/package/2006/relationships}Relationships")
  for rid,typ,target in [("styles","http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles","styles.xml"),("footer","http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer","footer.xml")]+relationships:SubElement(rels,"{http://schemas.openxmlformats.org/package/2006/relationships}Relationship",Id=rid,Type=typ,Target=target)
  with ZipFile(path,"w",ZIP_DEFLATED) as z:
   for name,data in [("[Content_Types].xml",content),("_rels/.rels",relroot),("word/document.xml",tostring(doc,encoding="utf-8",xml_declaration=True)),("word/styles.xml",tostring(styles,encoding="utf-8",xml_declaration=True)),("word/footer.xml",tostring(footer,encoding="utf-8",xml_declaration=True)),("word/_rels/document.xml.rels",tostring(rels,encoding="utf-8",xml_declaration=True))]:z.writestr(name,data)
   for filename,data,rid in media.values():z.writestr("word/media/"+filename,data)
  with ZipFile(path) as z:
   if z.testzip() is not None:raise ValueError("Corrupt Word archive")
   for name in z.namelist():
    if name.endswith((".xml",".rels")):fromstring(z.read(name))
 def pdf(self,path):
  renderer=PDFRenderer(path,self.title)
  renderer.cover(self.title,self.subtitle,len(self.blocks),self.figures)
  for block in self.blocks:renderer.block(block)
  return renderer.finish()
@lru_cache(maxsize=12)
def load_image(path):
 with Image.open(path) as im:return np.asarray(im.convert("RGB"))
class PDFRenderer:
 def __init__(self,path,title):
  self.pdf=PdfPages(path,metadata={"Title":title,"Author":"ChainShield research evidence","Subject":"Dataset preparation, experiments, calibration and frozen final testing"})
  self.title=title;self.fig=None;self.page=0;self.y=0
 def new(self):
  if self.fig is not None:self.flush()
  self.page+=1;self.fig=plt.figure(figsize=(8.27,11.69),facecolor="white")
  self.fig.add_artist(Rectangle((0,0.953),1,.047,transform=self.fig.transFigure,color="#163d60",zorder=0))
  self.fig.text(.055,.973,self.title[:90],fontsize=7,color="white",va="center")
  self.fig.text(.055,.025,"Recorded evidence | Models and data unchanged by report generation",fontsize=7,color="#536b82")
  self.fig.text(.94,.025,str(self.page),fontsize=8,ha="right",color="#536b82")
  self.y=.925
 def flush(self):
  if self.fig is not None:self.pdf.savefig(self.fig);plt.close(self.fig);self.fig=None
 def space(self,h):
  if self.fig is None:self.new()
  if self.y-h<.06:self.new()
 def text(self,text,size=9,color="#243247",bold=False,width=None):
  width=width or int(104*(9/size));lines=[]
  for line in str(text).splitlines() or [""]:lines.extend(textwrap.wrap(line,width=max(25,width),break_long_words=True,replace_whitespace=False) or [""])
  step=size*1.32/(11.69*72)
  for line in lines:
   self.space(step+.003);self.fig.text(.06,self.y,line,fontsize=size,color=color,va="top",weight="bold" if bold else "normal");self.y-=step
  self.y-=.008
 def cover(self,title,subtitle,blocks,figures):
  self.new();self.y=.83;self.text("CHAINSHIELD AI CAPSTONE",14,color="#176d86",bold=True);self.y-=.04
  self.text(title,25,bold=True,width=36);self.y-=.03;self.text(subtitle,12,width=72);self.y-=.05
  self.text(f"{blocks} evidence blocks | {figures} illustrations",11,color="#176d86",bold=True)
  self.text("Scope: preparation and EDA through frozen model selection, calibration and sealed final tests. Application services, RAG, agents and dashboard remain separate implementation work.",11,width=75)
  self.text("This document compiles saved evidence. It does not retrain models, change labels or choose parameters using final-test outcomes.",11,width=75)
  self.new()
 def source(self,b):
  if b.get("source"):self.text("Evidence: "+b["source"],6.5,color="#5a7085",width=143)
 def block(self,b):
  kind=b["kind"]
  if kind=="heading":
   self.space(.08);self.y-=.008;self.text(b["text"],15 if b["level"]==1 else 12,color="#163d60" if b["level"]==1 else "#176d86",bold=True,width=64 if b["level"]==1 else 82)
  elif kind=="paragraph":self.text(b["text"]);self.source(b)
  elif kind=="code":
   self.space(.07);self.text(b["title"],10,bold=True);self.text(b["text"],7.3,width=118);self.source(b)
  elif kind=="table":self.table(b)
  elif kind=="figure":self.image_page(b)
 def image_page(self,b):
  self.flush();self.page+=1
  image=load_image(b["path"]);ratio=image.shape[0]/image.shape[1]
  width,height=(11.69,8.27) if ratio<.85 else (8.27,11.69)
  self.fig=plt.figure(figsize=(width,height),facecolor="white")
  self.fig.add_artist(Rectangle((0,.953),1,.047,transform=self.fig.transFigure,color="#163d60"))
  self.fig.text(.055,.973,self.title[:110],fontsize=8,color="white",va="center")
  available_w=.9*width;available_h=.70*height
  image_w=min(available_w,available_h/ratio);image_h=image_w*ratio
  ax=self.fig.add_axes([.5-image_w/width/2,.91-image_h/height,image_w/width,image_h/height]);ax.imshow(image);ax.axis("off")
  self.fig.text(.055,.175,"\n".join(textwrap.wrap(b["caption"],width=155 if width>10 else 110)),fontsize=8.5,color="#163d60",va="top",weight="bold")
  if b.get("source"):self.fig.text(.055,.105,"\n".join(textwrap.wrap("Evidence: "+b["source"],width=190 if width>10 else 133)),fontsize=6.5,color="#536b82",va="top")
  self.fig.text(.055,.025,"Saved evidence | Zoom in the HTML or use the included native-resolution assets",fontsize=7,color="#536b82")
  self.fig.text(.94,.025,str(self.page),fontsize=8,ha="right",color="#536b82")
  self.flush()
 def table(self,b):
  headers=b["headers"];n=len(headers)
  maxlens=[max([len(str(headers[i]))]+[min(60,len(row[i])) for row in b["rows"]]) for i in range(n)]
  weights=np.array([max(10,min(28,m)) for m in maxlens],dtype=float);weights/=weights.sum();widths=.88*weights
  chars=[max(6,int(w*8.27*72/(7.0*.51))) for w in widths]
  def row(value,header=False):
   cells=[textwrap.wrap(str(c),width=chars[i],break_long_words=True) or [""] for i,c in enumerate(value)]
   line_count=max(map(len,cells));height=max(.026,line_count*.0125+.009)
   self.space(height)
   x=.06
   for i,lines in enumerate(cells):
    color="#163d60" if header else ("#f1f6fa" if self.stripe%2==0 else "#ffffff")
    self.fig.add_artist(Rectangle((x,self.y-height),widths[i],height,transform=self.fig.transFigure,facecolor=color,edgecolor="#cad7e2",linewidth=.35,zorder=0))
    self.fig.text(x+.004,self.y-.005,"\n".join(lines),fontsize=7.1,color="white" if header else "#243247",va="top",weight="bold" if header else "normal",linespacing=1.15)
    x+=widths[i]
   self.y-=height
  self.space(.07);self.text(b["title"],10,bold=True);self.stripe=0;row(headers,True)
  for value in b["rows"]:
   # Repeat header when a row needs a new page.
   lines=max(len(textwrap.wrap(str(c),width=chars[i])) or 1 for i,c in enumerate(value));height=max(.026,lines*.0125+.009)
   if self.y-height<.06:self.new();self.text(b["title"]+" (continued)",10,bold=True);row(headers,True)
   row(value);self.stripe+=1
  self.y-=.008;self.source(b)
 def finish(self):
  self.flush();self.pdf.close();return self.page
