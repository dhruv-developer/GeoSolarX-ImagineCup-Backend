"""LLM client wrapper supporting Groq and Azure OpenAI.

Provides a single `chat_completion(prompt: str) -> str` function that will
prefer Azure OpenAI when `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_KEY` are
configured; otherwise falls back to the existing Groq client via
`GROQ_API_KEY` (the codebase already uses Groq).
"""
import os
import logging
import json

logger = logging.getLogger("llm_client")

AZURE_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_KEY = os.getenv("AZURE_OPENAI_KEY")
AZURE_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT")

GROQ_API_KEY = os.getenv("GROQ_API_KEY")

def chat_completion(prompt: str) -> str:
    """Return a string response for the prompt using the configured provider."""
    # Prefer Azure OpenAI if configured
    if AZURE_ENDPOINT and AZURE_KEY and AZURE_DEPLOYMENT:
        try:
            from azure.core.credentials import AzureKeyCredential
            from azure.ai.openai import OpenAIClient

            client = OpenAIClient(AZURE_ENDPOINT, AzureKeyCredential(AZURE_KEY))
            resp = client.get_chat_response(deployment=AZURE_DEPLOYMENT, messages=[{"role":"user","content":prompt}])
            # `get_chat_response` returns a ChatResponse; extract text
            content = []
            for choice in resp.choices:
                if hasattr(choice, "delta") and choice.delta:
                    # streaming-like structure
                    content.append(choice.delta.get("content", ""))
                else:
                    content.append(getattr(choice, "message", {}).get("content", ""))
            return "".join(content).strip()
        except Exception as e:
            logger.warning("Azure OpenAI call failed, falling back to Groq: %s", e)

    # Fallback: Groq
    if GROQ_API_KEY:
        try:
            from groq import Groq
            client = Groq(api_key=GROQ_API_KEY)
            resp = client.chat.completions.create(model="llama-3.3-70b-versatile", messages=[{"role":"user","content":prompt}])
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            logger.error("Groq call failed: %s", e)
            raise

    raise RuntimeError("No LLM provider configured. Set AZURE_OPENAI_* or GROQ_API_KEY.")
