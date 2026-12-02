"""Audited ASCII-whitespace-only source-span restoration; no semantic validation.

This helper never changes prose, source text, citations or validators. Call the
existing validate_synthesis() on its returned candidate before using any draft.
"""
from __future__ import annotations
import hashlib
from .generation import finite_copy
from chainshield.services.types import ServiceFault

VERSION='ascii-whitespace-source-span-v1'
ASCII_WHITESPACE=frozenset(' \t\r\n\f\v')
MAX_QUOTE=6000

def _projection(text):
    """Collapse ASCII whitespace runs, retaining original character coordinates."""
    chars=[];starts=[];ends=[];i=0
    while i<len(text):
        if text[i] in ASCII_WHITESPACE:
            j=i+1
            while j<len(text) and text[j] in ASCII_WHITESPACE:j+=1
            if chars and j<len(text):
                chars.append(' ');starts.append(i);ends.append(j)
            i=j
        else:
            chars.append(text[i]);starts.append(i);ends.append(i+1);i+=1
    return ''.join(chars),starts,ends

def _sources(evidence):
    if not isinstance(evidence,list):raise ServiceFault('QUOTE_EVIDENCE','Expected evidence records')
    sources={}
    for row in evidence:
        if not isinstance(row,dict):raise ServiceFault('QUOTE_EVIDENCE','Malformed evidence record')
        cid=row.get('citation_id');body=row.get('text')
        if not isinstance(cid,str) or not cid or cid in sources or not isinstance(body,str) or not body.strip():
            raise ServiceFault('QUOTE_EVIDENCE','Evidence requires unique citation IDs and nonempty source text')
        sources[cid]=body
    return sources

def resolve_quotes(candidate,evidence):
    """Return copied candidate + audit; unresolved quotations stay unchanged.

Only originally non-exact quotes are eligible for restoration. They must have
one occurrence in the cited source after ASCII whitespace projection. Other
normalizations (Unicode, spelling, punctuation, case, hyphens) are forbidden.
Exact quotes already accepted by the existing rule are retained as-is, even
when their text occurs more than once. No acceptance or semantic claim follows.
"""
    value=finite_copy(candidate);sources=_sources(finite_copy(evidence))
    if not isinstance(value,dict) or set(value)!={'abstained','paragraphs'} or type(value['abstained']) is not bool:
        raise ServiceFault('SYNTHESIS_SCHEMA','Expected abstained flag and cited paragraphs')
    paragraphs=value['paragraphs']
    if not isinstance(paragraphs,list) or len(paragraphs)>6 or (value['abstained'] and paragraphs) or (not value['abstained'] and not paragraphs):
        raise ServiceFault('SYNTHESIS_SCHEMA','Abstention needs no paragraphs; a draft needs one to six')
    audit=[];projections={};changed=0;unresolved=0
    for pi,paragraph in enumerate(paragraphs):
        if not isinstance(paragraph,dict) or set(paragraph)!={'text','supports'} or not isinstance(paragraph['text'],str) or not paragraph['text'].strip() or len(paragraph['text'])>2000:
            raise ServiceFault('SYNTHESIS_SCHEMA','Malformed paragraph')
        supports=paragraph['supports']
        if not isinstance(supports,list) or not 1<=len(supports)<=5:
            raise ServiceFault('SYNTHESIS_SCHEMA','Expected one to five support quotations')
        for si,support in enumerate(supports):
            if not isinstance(support,dict) or set(support)!={'citation_id','quote'}:
                raise ServiceFault('SYNTHESIS_SCHEMA','Malformed support quotation')
            cid=support['citation_id'];raw=support['quote']
            entry={'paragraph_index':pi,'support_index':si,'citation_id':cid,'raw_quote':raw,'resolution_version':VERSION,'semantic_support_verified':False}
            body=sources.get(cid) if isinstance(cid,str) else None
            status=None;span=None
            if body is None:status='unresolved_citation'
            elif not isinstance(raw,str) or not raw.strip() or len(raw)>MAX_QUOTE:status='unresolved_quote_bounds'
            else:
                entry['source_text_sha256']=hashlib.sha256(body.encode('utf-8')).hexdigest()
                position=body.find(raw)
                if position>=0:
                    status='already_exact';span=(position,position+len(raw))
                else:
                    needle,_,_=_projection(raw)
                    if cid not in projections:projections[cid]=_projection(body)
                    projected,starts,ends=projections[cid]
                    first=projected.find(needle) if needle else -1
                    if first<0:status='unresolved_content_difference'
                    elif projected.find(needle,first+1)>=0:status='unresolved_ambiguous_span'
                    else:
                        begin=starts[first];end=ends[first+len(needle)-1]
                        original=body[begin:end]
                        if not original.strip() or len(original)>MAX_QUOTE:status='unresolved_source_span_bounds'
                        elif _projection(original)[0]!=needle:status='unresolved_projection_mismatch'
                        else:
                            support['quote']=original;changed+=1;status='restored_ascii_whitespace';span=(begin,end)
            entry['status']=status
            if span is not None:
                entry['source_start_char'],entry['source_end_char']=span
                entry['resolved_quote']=body[span[0]:span[1]]
            else:unresolved+=1
            audit.append(entry)
    return {'candidate':value,'audit':audit,'changed_count':changed,'unresolved_count':unresolved,'resolution_version':VERSION,'semantic_support_verified':False,'validation_still_required':True}
