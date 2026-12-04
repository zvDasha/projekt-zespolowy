import hashlib
import os
import threading
from typing import Protocol

import numpy as np

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_CACHE_DIR = os.getenv("MODEL_CACHE_DIR", "/models")

class Embedder(Protocol):
    def encode(self, texts: list[str]) -> np.ndarray: ...

class FastEmbedder:
    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=MODEL_NAME, cache_dir=MODEL_CACHE_DIR)

    def encode(self, texts: list[str]) -> np.ndarray:
        return np.array(list(self._model.embed(texts)), dtype=np.float32)

_embedder: Embedder | None = None
_lock = threading.Lock()

def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        with _lock:
            if _embedder is None:
                _embedder = FastEmbedder()
    return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    global _embedder
    _embedder = embedder
    _book_cache.clear()

def normalize_rows(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


_book_cache: dict[int, tuple[str, np.ndarray]] = {}

def _text_hash(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()

def embed_books(books: dict[int, str]) -> dict[int, np.ndarray]:
    missing = [
        (book_id, text)
        for book_id, text in books.items()
        if _book_cache.get(book_id, ("",))[0] != _text_hash(text)
    ]
    if missing:
        vectors = normalize_rows(get_embedder().encode([text for _, text in missing]))
        for (book_id, text), vector in zip(missing, vectors):
            _book_cache[book_id] = (_text_hash(text), vector)
    return {book_id: _book_cache[book_id][1] for book_id in books}


def embed_text(text: str) -> np.ndarray:
    return normalize_rows(get_embedder().encode([text]))[0]

def embed_texts(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    return normalize_rows(get_embedder().encode(texts))


if __name__ == "__main__":
    import sys

    from app.database import SessionLocal
    from app.models import Book
    from app.recommendations import _book_text

    query = " ".join(sys.argv[1:]) or "Lubię kosmos i science-fiction"
    with SessionLocal() as db:
        books = db.query(Book).all()
    vectors = embed_books({b.id: _book_text(b) for b in books})

    same_book = next((b for b in books if b.title.lower().startswith(query.lower())), None)
    if same_book:
        query_vector = vectors[same_book.id]
        books = [b for b in books if b.id != same_book.id]
        print(f'Books similar to "{same_book.title}":\n')
    else:
        query_vector = embed_text(query)
        print(f'Query: "{query}"\n')

    for book in sorted(books, key=lambda b: -float(vectors[b.id] @ query_vector)):
        print(f"{float(vectors[book.id] @ query_vector):.3f}  {book.title}")