"""Model access through LangChain, plus record/replay so tests need no API key.

Replay is not a fake model. Recordings are real answers from an earlier `record` run, and an
unknown prompt fails loudly instead of inventing one.
"""

import hashlib
import json
import threading
from functools import lru_cache
from pathlib import Path

from langchain_core.caches import BaseCache
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from pydantic import BaseModel

from .config import ROOT, settings

RECORDINGS = ROOT / "data" / "recordings"


class LLMUnavailable(RuntimeError):
    """The model could not answer after retries and backup."""


class LLMRefused(LLMUnavailable):
    """The provider's content filter blocked this text. The model itself is fine."""


class RecordingCache(BaseCache):
    """A LangChain cache in one readable JSON file per output schema.

    The key covers the prompt and the schema, so changing either one needs a new recording."""

    def __init__(self, path: Path, mode: str, schema: str):
        self.path, self.mode, self.schema = path, mode, schema
        self.lock = threading.Lock()
        self.saved: dict[str, list[dict]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def _key(self, prompt: str) -> str:
        return hashlib.sha256(f"{self.schema}\n{prompt}".encode()).hexdigest()[:24]

    def lookup(self, prompt: str, llm_string: str):
        tool_calls = self.saved.get(self._key(prompt))
        if tool_calls is not None:
            return [ChatGeneration(message=AIMessage(content="", tool_calls=tool_calls))]
        if self.mode == "replay":
            raise LLMUnavailable(
                "No recorded answer for this prompt. Set LLM_MODE=live (or record) with an API key."
            )
        return None

    def update(self, prompt: str, llm_string: str, return_val) -> None:
        with self.lock:
            self.saved[self._key(prompt)] = [
                {"name": call["name"], "args": call["args"], "id": "recorded"}
                for call in return_val[0].message.tool_calls
            ]
            self.path.write_text(
                json.dumps(self.saved, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
            )

    def clear(self, **kwargs) -> None:
        self.saved = {}


def _azure(cache):
    s = settings()
    replay = s.llm_mode == "replay"
    return AzureChatOpenAI(
        azure_endpoint=s.azure_openai_endpoint or ("https://replay.invalid" if replay else None),
        api_key=s.azure_openai_api_key or ("replay" if replay else None),
        azure_deployment=s.azure_openai_deployment,
        api_version=s.azure_openai_api_version,
        temperature=0,
        timeout=15,
        max_retries=2,
        cache=cache,
    )


def _openai(cache):
    s = settings()
    return ChatOpenAI(
        model=s.openai_model,
        api_key=s.openai_api_key,
        temperature=0,
        timeout=15,
        max_retries=2,
        cache=cache,
    )


@lru_cache
def _cache(schema: type[BaseModel]) -> RecordingCache | None:
    mode = settings().llm_mode
    if mode == "live":
        return None
    path = RECORDINGS / f"{schema.__name__}.json"
    return RecordingCache(path, mode, json.dumps(schema.model_json_schema(), sort_keys=True))


def structured_chain(prompt: ChatPromptTemplate, schema: type[BaseModel]) -> Runnable:
    """prompt -> model -> validated Pydantic object, with OpenAI as backup if both are set up."""
    s = settings()
    cache = _cache(schema)
    models = [_azure(cache) if s.llm_provider == "azure_openai" else _openai(cache)]
    if s.llm_provider == "azure_openai" and s.openai_api_key and s.llm_mode != "replay":
        models.append(_openai(cache))
    chains = [prompt | m.with_structured_output(schema, method="function_calling", strict=True)
              for m in models]  # fmt: skip
    return chains[0].with_fallbacks(chains[1:]) if len(chains) > 1 else chains[0]


def ask(chain: Runnable, inputs: dict, name: str):
    """Run a chain. Any failure becomes LLMUnavailable, so callers handle one error type."""
    try:
        result = chain.invoke(inputs, config={"run_name": name})
    except LLMUnavailable:
        raise
    except Exception as error:
        if getattr(error, "code", None) == "content_filter" or "content management" in str(error):
            raise LLMRefused(f"{name}: blocked by the content filter") from error
        raise LLMUnavailable(f"{name}: {type(error).__name__}: {error}") from error
    if result is None:
        raise LLMUnavailable(f"{name}: the model returned no structured answer")
    return result
