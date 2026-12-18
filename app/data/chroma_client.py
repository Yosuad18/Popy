"""Cliente local de ChromaDB con una funcion de embeddings predeterminada."""

import hashlib
import math

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from dotenv import load_dotenv

load_dotenv()

_embedding_function = None
_client = None


class LocalHashEmbeddingFunction(EmbeddingFunction[Documents]):
    """Generates deterministic dense vectors without external APIs or model downloads."""

    def __init__(self) -> None:
        pass

    def __call__(self, input: Documents) -> Embeddings:
        documents = list(input)
        vectors = []
        dimension = 128
        for document in documents:
            vector = [0.0] * dimension
            for token in str(document).lower().split():
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:2], "big") % dimension
                sign = 1.0 if digest[2] % 2 else -1.0
                vector[index] += sign
            norm = math.sqrt(sum(value * value for value in vector))
            if norm:
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors

    def embed_query(self, input: Documents) -> Embeddings:
        return self(input)

    @staticmethod
    def name() -> str:
        return "popy_local_hash"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> "LocalHashEmbeddingFunction":
        return LocalHashEmbeddingFunction()


def get_embedding_function():
    """Returns a singleton local embedding function."""
    global _embedding_function
    if _embedding_function is None:
        _embedding_function = LocalHashEmbeddingFunction()
    return _embedding_function


def get_qwen_embedding_function():
    """Backward-compatible alias for the local embedding function."""
    return get_embedding_function()


def get_chroma_client() -> chromadb.ClientAPI:
    """Returns a singleton persistent local ChromaDB client."""
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=".chroma")
    return _client


def get_collection(name: str = "ecommerce"):
    """Returns or creates a collection with local embeddings."""
    client = get_chroma_client()
    embedding_function = get_embedding_function()
    return client.get_or_create_collection(
        name=name,
        embedding_function=embedding_function,
    )
