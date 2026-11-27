"""Optional local LLM fallback client via Ollama REST API."""

from app.ingestion.llm.ollama_client import OllamaClient, get_ollama_client

__all__ = ["OllamaClient", "get_ollama_client"]
