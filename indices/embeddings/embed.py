"""Turn text into vectors with a model hosted through Hugging Face.

The same model must embed the corpus and the queries, so both go through here.
"""
import json, os, time, urllib.error, urllib.request
from pathlib import Path

import numpy as np

MODEL = "Qwen/Qwen3-Embedding-8B"
# One fixed host, because hosts can run the same model at different precision.
URL = "https://router.huggingface.co/deepinfra/v1/openai/embeddings"
KEY_FILE = Path.home() / ".keys/huggingface.txt"
# This model expects an instruction in front of queries, and none in front of passages.
QUERY = ("Instruct: Given a legal proposition or question, retrieve passages from court opinions "
         "that support or address it\nQuery:")


class EmbeddingError(Exception):
    pass


def key():
    if os.environ.get("HF_TOKEN"):
        return os.environ["HF_TOKEN"].strip()
    try:
        return KEY_FILE.read_text().strip()
    except OSError:
        raise EmbeddingError(f"No Hugging Face key: set HF_TOKEN or put one in {KEY_FILE}") from None


def embed(texts, tries=6):
    """Return one unit-length float32 row for each text."""
    body = json.dumps({"model": MODEL, "input": texts, "encoding_format": "float"}).encode()
    request = urllib.request.Request(URL, body, {
        "Authorization": f"Bearer {key()}", "Content-Type": "application/json",
        "User-Agent": "embed-client"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                data = json.load(response)["data"]
            break
        except urllib.error.HTTPError as e:
            problem = f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}"
            if e.code == 402:
                raise EmbeddingError(f"The Hugging Face account is out of credit. {problem}") from None
            if e.code < 500 and e.code not in (408, 429):
                raise EmbeddingError(problem) from None
        except (OSError, ValueError, KeyError) as e:
            problem = f"{type(e).__name__}: {e}"
        if attempt == tries - 1:
            raise EmbeddingError(f"Gave up after {tries} tries. {problem}")
        time.sleep(2 ** attempt)
    if sorted(d["index"] for d in data) != list(range(len(texts))):
        raise EmbeddingError("The reply does not have one vector for each text")
    rows = np.array([d["embedding"] for d in sorted(data, key=lambda d: d["index"])], dtype=np.float32)
    return shorten(rows, rows.shape[1])


def shorten(rows, dims):
    """Keep the first dims numbers of each vector, which this model is trained to allow."""
    rows = rows[:, :dims]
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or not norms.all():
        raise EmbeddingError("A vector is empty or not a number")
    return rows / norms


def embed_query(query, dims):
    return shorten(embed([QUERY + query]), dims)[0]
