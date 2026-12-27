"""RAG over the FAQ and price list: retrieve, answer only from the text, or admit not knowing."""

import hashlib
import re
import tarfile
import threading
import urllib.request
from functools import lru_cache

import numpy as np
import onnxruntime
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.vectorstores import InMemoryVectorStore
from langsmith import traceable
from tokenizers import Tokenizer

from .config import ROOT
from .domain import GroundedAnswer
from .llm import ask, structured_chain

MODEL_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
MODEL_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
MODEL_DIR = ROOT / ".models" / "all-MiniLM-L6-v2"
_download_lock = threading.Lock()

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer questions on a phone call for a home appliance repair service.\n"
            "Use only the context passages. Never use outside knowledge, never estimate and never "
            "do arithmetic on prices.\n"
            "The total cost of repairing a fault is not in the context, because it is known only "
            "after inspection. For that question use status partial and give only the visit charge.\n"
            "Keep prices exactly as written.\n\n"
            "Context:\n{context}",
        ),
        ("human", "{question}\n\n(Write the answer in {language}.)"),
    ]
)


class MiniLM(Embeddings):
    """all-MiniLM-L6-v2 on CPU. Runs locally, so customer questions are not sent to an
    embedding service. English only, which is enough: the detail agent hands over the
    question already translated to English."""

    def __init__(self):
        with _download_lock:  # parallel calls can all ask the first FAQ question at once
            if not (MODEL_DIR / "onnx" / "model.onnx").exists():
                self._download()
        self.tokenizer = Tokenizer.from_file(str(MODEL_DIR / "onnx" / "tokenizer.json"))
        self.tokenizer.enable_truncation(256)
        self.tokenizer.enable_padding()
        self.session = onnxruntime.InferenceSession(
            str(MODEL_DIR / "onnx" / "model.onnx"), providers=["CPUExecutionProvider"]
        )

    @staticmethod
    def _download() -> None:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        archive = MODEL_DIR / "onnx.tar.gz"
        urllib.request.urlretrieve(MODEL_URL, archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != MODEL_SHA256:
            archive.unlink()
            raise RuntimeError("Embedding model download is corrupt (checksum mismatch)")
        with tarfile.open(archive) as tar:
            tar.extractall(MODEL_DIR, filter="data")
        archive.unlink()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        encoded = self.tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        tokens = self.session.run(
            None,
            {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)},
        )[0]
        weights = mask[..., None]
        vectors = (tokens * weights).sum(axis=1) / weights.sum(axis=1)
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def load_passages() -> list[Document]:
    """One passage per '## heading', so every price stays with the service it belongs to."""
    passages = []
    for path in sorted((ROOT / "knowledge").glob("*.md")):
        for section in re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]:
            title, _, body = section.partition("\n")
            source = f"{path.stem}#{title.strip().lower().replace(' ', '-')}"
            passages.append(Document(f"{title.strip()}. {body.strip()}", metadata={"id": source}))
    return passages


@lru_cache
def _store() -> InMemoryVectorStore:
    store = InMemoryVectorStore(MiniLM())
    store.add_documents(load_passages())
    return store


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}


@traceable(name="retrieve", run_type="retriever")
def retrieve(question: str, k: int = 4) -> list[Document]:
    return _store().similarity_search(question, k=k)


def answer_question(question: str, language: str) -> GroundedAnswer:
    passages = retrieve(question)
    context = "\n".join(f"[{p.metadata['id']}] {p.page_content}" for p in passages)
    answer: GroundedAnswer = ask(
        structured_chain(PROMPT, GroundedAnswer),
        {
            "question": question,
            "context": context,
            "language": "Hindi (Devanagari script)" if language == "hi" else "English",
        },
        name="faq_answer",
    )
    # Last check before a customer hears it: no number that is not in the retrieved text.
    if not numbers_in(answer.answer) <= numbers_in(context):
        return GroundedAnswer(status="not_found", answer="", source_ids=[])
    return answer
