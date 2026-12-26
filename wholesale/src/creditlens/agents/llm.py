"""Provider-agnostic LLM client. The graph talks only to LLMClient, so Claude and GPT are one env-var switch.

Environment:
  LLM_PROVIDER  anthropic | openai          (default: anthropic)
  LLM_MODEL     model id for that provider  (default: claude-sonnet-5-5)
  ANTHROPIC_API_KEY / OPENAI_API_KEY        read by the provider SDK, never logged here
"""

from __future__ import annotations

import os
from typing import Protocol, TypeVar

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

S = TypeVar("S", bound=BaseModel)

DEFAULT_PROVIDER = "anthropic"
DEFAULT_MODEL = "claude-sonnet-5-5"


class LLMClient(Protocol):
    model_id: str
    provider: str

    def structured(self, schema: type[S], system: str, user: str) -> S: ...

    def text(self, system: str, user: str) -> str: ...


class ChatModelClient:
    """Wraps a LangChain chat model. Temperature 0 so repeated runs match as closely as the model allows."""

    def __init__(self, provider: str | None = None, model: str | None = None):
        self.provider = provider or os.environ.get("LLM_PROVIDER", DEFAULT_PROVIDER)
        self.model_id = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL)
        self._chat = init_chat_model(model=self.model_id, model_provider=self.provider, temperature=0)

    def structured(self, schema: type[S], system: str, user: str) -> S:
        runnable = self._chat.with_structured_output(schema)
        result = runnable.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        return result if isinstance(result, schema) else schema.model_validate(result)

    def text(self, system: str, user: str) -> str:
        message = self._chat.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        content = message.content
        if isinstance(content, list):  # some providers return content blocks
            content = "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
        return str(content)


def make_client() -> ChatModelClient:
    """Build the client from the environment. Raises if the provider's API key is missing."""
    provider = os.environ.get("LLM_PROVIDER", DEFAULT_PROVIDER)
    key_var = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(provider)
    if key_var and not os.environ.get(key_var):
        raise RuntimeError(f"{key_var} is not set. Add it to .env or the environment before a live run.")
    return ChatModelClient()
