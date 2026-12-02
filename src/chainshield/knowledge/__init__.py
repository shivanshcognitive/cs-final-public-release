"""Offline, locator-preserving knowledge preparation; no index or provider."""
from .schemas import IngestionError
from .ingestion import extract_html, extract_markdown, extract_pdf, load_sources, run_extraction
__all__ = ["IngestionError", "extract_html", "extract_markdown", "extract_pdf", "load_sources", "run_extraction"]
