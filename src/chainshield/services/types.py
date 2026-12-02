"""Serializable service contracts; no persistence or network side effects."""
from __future__ import annotations
from dataclasses import dataclass,asdict,field
from typing import Any

@dataclass(frozen=True)
class ServiceError:
    code: str
    message: str
    fields: tuple[str,...] = ()

@dataclass(frozen=True)
class Prediction:
    model_id: str
    dataset: str
    task: str
    status: str
    label: str|int|None
    raw_label: str|int|None
    confidence: float|None
    classes: tuple[str|int,...] = ()
    raw_probabilities: dict[str,float] = field(default_factory=dict)
    calibrated_probabilities: dict[str,float] = field(default_factory=dict)
    calibration_method: str = ""
    reason_codes: tuple[str,...] = ()
    warnings: tuple[str,...] = ()
    model_version: str = ""
    provenance: dict[str,Any] = field(default_factory=dict)
    explanation: dict[str,Any] = field(default_factory=dict)
    details: dict[str,Any] = field(default_factory=dict)

    def to_dict(self):return asdict(self)

@dataclass(frozen=True)
class ServiceResponse:
    service: str
    request_id: str
    status: str
    result: dict[str,Any]|None = None
    error: ServiceError|None = None
    schema_version: str = "1.0"

    def to_dict(self):return asdict(self)

class ServiceFault(Exception):
    """Known internal/configuration failure that can be safely exposed by code."""
    def __init__(self,code,message,fields=()):
        super().__init__(message)
        self.code,self.message,self.fields=code,message,tuple(fields)

def failed(service,request_id,fault):
    return ServiceResponse(service,request_id,"invalid_input" if fault.code.startswith("INPUT_") else "error",error=ServiceError(fault.code,fault.message,fault.fields))
