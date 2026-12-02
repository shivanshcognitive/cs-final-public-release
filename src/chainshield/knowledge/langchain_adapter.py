"""LangChain invokes the same Knowledge Service; no second vector store or LLM."""
from typing import Any
from pydantic import ConfigDict,Field
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langsmith import tracing_context
from chainshield.services.types import ServiceFault

class KnowledgeRetriever(BaseRetriever):
    service:Any=Field(exclude=True)
    backend:str="dense"
    variant:int=160
    source_scope:str="auto"
    hybrid_strategy:str|None=None
    top_k:int=5
    filters:dict=Field(default_factory=dict)
    model_config=ConfigDict(arbitrary_types_allowed=True)

    @classmethod
    def for_guidance(cls,root,*,source_scope="auto",filters=None):
        from .service import KnowledgeService
        return cls(service=KnowledgeService.for_guidance(root),backend="hybrid",variant=220,
                   top_k=5,source_scope=source_scope,filters={} if filters is None else filters)

    def _get_relevant_documents(self,query,*,run_manager):
        response=self.service.retrieve(query,backend=self.backend,variant=self.variant,
                                       top_k=self.top_k,filters=self.filters,source_scope=self.source_scope,hybrid_strategy=self.hybrid_strategy)
        if response.error:raise ServiceFault(response.error.code,response.error.message)
        return [Document(page_content=e["context_prefix"]+e["text"],
                         metadata={k:v for k,v in e.items() if k not in {"text","context_prefix"}})
                for e in response.result["evidence"]]

    def invoke(self,input,config=None,**kwargs):
        with tracing_context(enabled=False):
            return super().invoke(input,config=config,**kwargs)

    async def ainvoke(self,input,config=None,**kwargs):
        with tracing_context(enabled=False):
            return await super().ainvoke(input,config=config,**kwargs)
