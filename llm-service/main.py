"""STUB: llm-service.

What it stubs: an OpenAI-compatible model server.
What it does: POST /v1/chat/completions returns one fixed string in the
OpenAI chat-completion response shape; POST /v1/embeddings returns one fixed
768-dimension vector per input in the OpenAI embeddings response shape.
Nothing calls it yet. It exists so that every LLM call in the project goes
to LLM_BASE_URL and swapping in a real model is a URL change.
What the real version should do: serve a real model behind these same two
routes, for example vLLM or Ollama on EC2/EKS with a GPU node. Until then,
point LLM_BASE_URL at a hosted OpenAI-compatible API instead of this stub.
"""
import time

from fastapi import FastAPI
from pydantic import BaseModel

EMBEDDING_DIM = 768
STUB_EMBEDDING = [0.01] * EMBEDDING_DIM
STUB_REPLY = "This is a canned reply from the Yardbird llm-service stub. Replace me with a real model."

app = FastAPI(title="Yardbird llm-service (stub)", version="0.1.0")


class ChatRequest(BaseModel):
    model: str = "stub"
    messages: list[dict]


class EmbeddingsRequest(BaseModel):
    model: str = "stub"
    input: str | list[str]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/chat/completions")
def chat_completions(body: ChatRequest):
    return {
        "id": "chatcmpl-stub",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": STUB_REPLY},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


@app.post("/v1/embeddings")
def embeddings(body: EmbeddingsRequest):
    inputs = [body.input] if isinstance(body.input, str) else body.input
    return {
        "object": "list",
        "data": [
            {"object": "embedding", "index": i, "embedding": STUB_EMBEDDING}
            for i, _ in enumerate(inputs)
        ],
        "model": body.model,
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
    }
