"""Bounded retrieval and evidence coverage; never claim semantic verification."""
def retrieve(runtime,question):
 response=runtime.knowledge(question,'operational_guidance')
 value=response.get('result') or {};evidence=value.get('evidence',[])
 return {'response':response,'evidence_count':len(evidence),'coverage':'Sources retrieved; applicability requires review' if evidence else 'No supporting excerpts retrieved; reformulate or ask for more information','semantic_support_verified':False}
