"""Escaped, compact presentation for the isolated admin chat; no service execution."""
from html import escape
import math,re
from chainshield.dashboard.controller import safe_source_url

CSS = """<style>
.st-key-chainshield_admin_chat_fab {
 position:fixed!important;bottom:24px;right:24px;z-index:1000;
 width:62px!important;max-width:62px!important;height:62px!important;min-height:62px!important;
}
.st-key-chainshield_admin_chat_fab button {
 width:62px!important;min-width:62px!important;max-width:62px!important;
 height:62px!important;min-height:62px!important;padding:0!important;
 border-radius:50%!important;border:1px solid #397f84!important;
 background:linear-gradient(135deg,#173b53,#087e8b)!important;color:white!important;
 box-shadow:0 8px 26px #173b5347;display:flex;align-items:center;justify-content:center;
}
.st-key-chainshield_admin_chat_fab button [data-testid="stMarkdownContainer"] {
 position:absolute!important;width:1px!important;height:1px!important;
 overflow:hidden!important;clip-path:inset(50%);white-space:nowrap!important;
}
.st-key-chainshield_admin_chat_fab button [data-testid="stIconMaterial"] {font-size:28px;color:white;}
.st-key-chainshield_admin_chat_fab button [data-testid="stPopoverButtonIcon"] {display:none;}
[data-testid="stPopoverBody"]:has(.st-key-chainshield_admin_chat_panel) {
 --cs-chat-height:min(660px,calc(100dvh - 112px));
 width:410px!important;max-width:calc(100vw - 32px)!important;
 height:var(--cs-chat-height)!important;max-height:var(--cs-chat-height)!important;
 padding:0!important;overflow:hidden!important;border-radius:18px;
 border:1px solid #c5d8dd;box-shadow:0 18px 50px #173b5338;background:#f5f8fa;
}
.st-key-chainshield_admin_chat_panel {
 --cs-chat-height:min(660px,calc(100dvh - 112px));
 width:100%;min-width:0;height:var(--cs-chat-height)!important;
 min-height:0;gap:0!important;overflow:hidden!important;
}
.st-key-chainshield_admin_chat_panel .cs-chat-head {
 padding:13px 15px;background:linear-gradient(120deg,#173b53,#087e8b);color:white;
 display:flex;align-items:center;gap:10px;min-height:66px;box-sizing:border-box;
}
.cs-chat-head strong {display:block;font-size:16px;line-height:1.35;}
.cs-chat-head small {display:block;font-size:11px;opacity:.9;line-height:1.4;}
.cs-chat-avatar {display:flex;align-items:center;justify-content:center;width:33px;height:33px;
 border-radius:50%;background:#ffffff24;font-size:20px;flex-shrink:0;}
.st-key-chainshield_admin_chat_navigation {padding:5px 10px;gap:6px!important;background:white;border-bottom:1px solid #dfe8ed;}
.st-key-chainshield_admin_chat_navigation button {font-size:12px;min-height:30px;padding:3px 9px;}
.st-key-chainshield_admin_chat_panel [data-testid="stLayoutWrapper"]:has(> .st-key-chainshield_admin_chat_history),
.st-key-chainshield_admin_chat_history {
 height:calc(var(--cs-chat-height) - 220px)!important;min-height:100px!important;
 max-height:calc(var(--cs-chat-height) - 220px)!important;flex:none!important;
}
.st-key-chainshield_admin_chat_history {padding:9px 12px;background:#f5f8fa;overflow-x:hidden!important;}
.st-key-chainshield_admin_chat_history [data-testid="stVerticalBlock"] {gap:7px;}
.st-key-chainshield_admin_chat_panel [data-testid="stLayoutWrapper"]:has(> .st-key-chainshield_admin_chat_settings),
.st-key-chainshield_admin_chat_settings {
 height:calc(var(--cs-chat-height) - 150px)!important;max-height:calc(var(--cs-chat-height) - 150px)!important;min-height:100px!important;
}
.st-key-chainshield_admin_chat_settings {padding:10px 14px;background:white;}
.st-key-chainshield_admin_chat_settings p,.st-key-chainshield_admin_chat_settings label {font-size:12px;}
.st-key-chainshield_admin_chat_compose {padding:7px 12px 4px;background:white;border-top:1px solid #dfe8ed;}
.st-key-chainshield_admin_chat_compose textarea {font-size:13px!important;}
.st-key-chainshield_admin_chat_footer {padding:3px 13px 7px;background:white;min-height:28px!important;box-sizing:border-box;}
.st-key-chainshield_admin_chat_footer p {font-size:10.5px!important;line-height:1.3;color:#627783;}
.cs-chat-message {display:flex;margin:5px 0;min-width:0;}
.cs-chat-message.user {justify-content:flex-end;}
.cs-chat-card {max-width:100%;min-width:0;box-sizing:border-box;background:white;
 border:1px solid #e0e8ed;border-radius:13px 13px 13px 3px;padding:10px 12px;
 font-size:13px;line-height:1.48;color:#173b53;overflow-wrap:anywhere;}
.cs-chat-message.user .cs-chat-card {max-width:90%;background:#e4f1f3;border-radius:13px 13px 3px 13px;}
.cs-chat-card .cs-chat-title {font-size:14px;font-weight:650;line-height:1.4;margin-bottom:5px;}
.cs-chat-card .cs-chat-fact,.cs-chat-card .cs-chat-mode {font-size:11px;line-height:1.4;color:#536978;margin-top:5px;}
.cs-chat-card code {font-size:11px;white-space:normal;overflow-wrap:anywhere;}
.cs-chat-card details {margin-top:7px;border:1px solid #dce6ec;border-radius:8px;background:#f8fbfc;}
.cs-chat-card summary {font-size:12px;font-weight:600;padding:7px 9px;cursor:pointer;color:#087e8b;}
.cs-chat-detail {padding:0 9px 9px;font-size:12px;overflow-wrap:anywhere;}
.cs-chat-detail ul {padding-left:18px;margin:4px 0;}
.cs-chat-step {padding:5px 0;border-bottom:1px dashed #dce6ec;}
.cs-chat-step:last-child {border-bottom:0;}
.cs-chat-step small {display:block;color:#536978;font-size:11px;}
.cs-chat-table {max-width:100%;overflow-x:auto;margin:7px 0;border:1px solid #dce6ec;border-radius:8px;}
.cs-chat-table table {width:100%;border-collapse:collapse;table-layout:auto;font-size:11px;margin:0;}
.cs-chat-table th {font-size:10px;color:#087e8b;background:#edf5f6;white-space:normal;padding:5px 7px;text-align:left;}
.cs-chat-table td {padding:5px 7px;border-top:1px solid #e3eaee;white-space:normal;overflow-wrap:anywhere;vertical-align:top;}
.cs-chat-quote {padding:6px 8px;margin:6px 0;border-left:3px solid #087e8b;background:white;}
.cs-chat-quote a {color:#087e8b;font-size:11px;overflow-wrap:anywhere;}
.cs-chat-card .cs-chat-risk {display:inline-block;height:5px;background:#b57419;border-radius:3px;margin-right:5px;vertical-align:middle;}

.st-key-chainshield_admin_chat_panel > [data-testid="stElementContainer"]:has(.cs-chat-head) {
 height:66px!important;min-height:66px!important;flex:0 0 66px!important;
}
.st-key-chainshield_admin_chat_footer p {margin:0!important;}
/* Keep native wrapper flex sizing from shrinking the fixed header or composer. */
[data-testid="stPopoverBody"]:has(.st-key-chainshield_admin_chat_panel) > [data-testid="stVerticalBlock"] {
 height:100%!important;min-height:0!important;gap:0!important;overflow:hidden!important;
}
[data-testid="stPopoverBody"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"]:has(> .st-key-chainshield_admin_chat_panel) {
 height:100%!important;min-height:0!important;flex:1 1 0!important;
}
.st-key-chainshield_admin_chat_panel {height:100%!important;max-height:100%!important;flex-shrink:0!important;}
.st-key-chainshield_admin_chat_panel > [data-testid="stElementContainer"],
.st-key-chainshield_admin_chat_panel > [data-testid="stLayoutWrapper"] {flex-shrink:0!important;}
.st-key-chainshield_admin_chat_panel > [data-testid="stLayoutWrapper"]:has(> .st-key-chainshield_admin_chat_history),
.st-key-chainshield_admin_chat_panel > [data-testid="stLayoutWrapper"]:has(> .st-key-chainshield_admin_chat_settings) {
 flex:1 1 0!important;height:auto!important;max-height:none!important;min-height:0!important;
}
.st-key-chainshield_admin_chat_history,.st-key-chainshield_admin_chat_settings {
 height:100%!important;max-height:none!important;min-height:0!important;
}

.st-key-chainshield_admin_chat_panel > [data-testid="stElementContainer"]:has(.cs-chat-head) {height:66px!important;min-height:66px!important;flex:0 0 66px!important;}
.st-key-chainshield_admin_chat_footer p {margin:0!important;}
@media(max-width:600px) {
 .st-key-chainshield_admin_chat_fab {bottom:16px;right:16px;}
 [data-testid="stPopoverBody"]:has(.st-key-chainshield_admin_chat_panel) {max-width:calc(100vw - 24px)!important;}
 .cs-chat-card {font-size:12px;padding:9px 10px;}
}
</style>"""

def rich(value):
    text=escape(str(value))
    text=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',text)
    text=re.sub(r'`([^`]+)`',r'<code>\1</code>',text)
    lines=[]
    for line in text.splitlines():
        if re.match(r'^\s*#{1,6}\s',line):line='<strong>'+re.sub(r'^\s*#{1,6}\s','',line)+'</strong>'
        lines.append(line)
    return '<br>'.join(lines)

def milliseconds(value):
    if type(value) not in (int,float) or not math.isfinite(value) or value<0:return None
    return f'{value/1000:.1f} s' if value>=1000 else f'{value:.0f} ms'

def table(rows):
    rows=[r for r in rows if isinstance(r,dict)]
    if not rows:return ''
    keys=list(dict.fromkeys(str(k) for row in rows for k in row))
    header=''.join('<th>'+escape(k)+'</th>' for k in keys);body=[]
    for row in rows:
        cells=[]
        for key in keys:
            value=str(row.get(key,''));bar=''
            match=re.fullmatch(r'(\d+(?:\.\d+)?)%',value.strip())
            if match and 'risk' in key.lower():
                n=float(match.group(1))
                if math.isfinite(n) and 0<=n<=100:bar=f'<span class="cs-chat-risk" style="width:{n*.35:.1f}px"></span>'
            cells.append('<td>'+bar+escape(value)+'</td>')
        body.append('<tr>'+''.join(cells)+'</tr>')
    return '<div class="cs-chat-table"><table><thead><tr>'+header+'</tr></thead><tbody>'+''.join(body)+'</tbody></table></div>'

def details(label,content):
    return '<details><summary>'+escape(label)+'</summary><div class="cs-chat-detail">'+content+'</div></details>'

def answer_html(value,mode='built-in'):
    body=''
    if value.get('headline'):body+='<div class="cs-chat-title">'+rich(value['headline'])+'</div>'
    if value.get('text'):body+='<div>'+rich(value['text'])+'</div>'
    body+=table(value.get('table',[]))
    reasons=[{'Model term':str(item[0]),'Contribution':str(item[1])} for item in value.get('reasons',[]) if isinstance(item,(list,tuple)) and len(item)>=2]
    if reasons:body+=table(reasons)
    for fact in value.get('facts',[]):body+='<div class="cs-chat-fact">'+rich(fact)+'</div>'
    trace=[item for item in value.get('trace',[]) if isinstance(item,dict)];steps=value.get('steps') or [];checks=value.get('checks') or []
    if trace or steps or checks or milliseconds(value.get('elapsed_ms')) is not None:
        items=[]
        for item in trace:
            label=str(item.get('label') or item.get('tool') or 'Recorded step');status=str(item.get('status') or 'status not recorded').replace('_',' ')
            timing=milliseconds(item.get('ms'));suffix=status+(' | '+timing if timing is not None else '')
            items.append('<div class="cs-chat-step"><strong>'+escape(label)+'</strong><small>'+escape(suffix)+'</small>'+rich(item.get('detail',''))+'</div>')
        if not trace:
            items.extend('<div class="cs-chat-step">'+rich(step)+'</div>' for step in steps)
            if not steps:items.append('<div>No tool steps were recorded for this response.</div>')
        if len(checks)==2:items.append('<div>'+escape(str(checks[0]))+' of '+escape(str(checks[1]))+' recorded integrity checks held.</div>')
        elapsed=milliseconds(value.get('elapsed_ms'))
        if elapsed is not None:items.append('<div>Measured response time: '+escape(elapsed)+'.</div>')
        label='How I got this'+(' | '+str(len(trace))+' recorded steps' if trace else '')
        body+=details(label,''.join(items))
    questions=value.get('open') or []
    if questions:body+=details('Still needs checking ('+str(len(questions))+')','<ul>'+''.join('<li>'+rich(q)+'</li>' for q in questions)+'</ul>')
    quotes=[q for q in value.get('quotes',[]) if isinstance(q,dict)]
    if quotes:
        passages=[]
        for q in quotes:
            source=str(q.get('source','Source'));url=safe_source_url(source)
            ref=('<a href="'+escape(url,quote=True)+'" target="_blank" rel="noopener noreferrer">'+escape(source)+'</a>') if url else '<small>'+escape(source)+'</small>'
            passages.append('<div class="cs-chat-quote">'+rich(q.get('text',''))+'<br>'+ref+'</div>')
        body+=details('Related passages ('+str(len(quotes))+')',''.join(passages))
    body+='<div class="cs-chat-mode">Mode: '+escape(str(mode))+('</div>')
    return '<div class="cs-chat-message assistant"><div class="cs-chat-card">'+body+'</div></div>'

def user_html(text):
    return '<div class="cs-chat-message user"><div class="cs-chat-card">'+rich(text)+'</div></div>'

def header_html():
    return '<div class="cs-chat-head"><div class="cs-chat-avatar" aria-hidden="true">&#9671;</div><div><strong>Ask ChainShield</strong><small>Synthetic demo | Separate admin chat</small></div></div>'

def greeting_html():
    return answer_html({'text':'Hello. I can help inspect the synthetic demo orders, messages and logistics guidance.','facts':['Try: Analyze all orders','Why is order 1006 risky?','Add order 1006 and SIG-01, then investigate my case.']})
