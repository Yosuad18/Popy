import chromadb

from app.data.chroma_client import LocalHashEmbeddingFunction
from app.data.restaurant_data import menu_documents
from app.rag import retriever


def test_local_embedding_function_can_query_chroma():
    client = chromadb.EphemeralClient()
    collection = client.create_collection(
        name="menu-test",
        embedding_function=LocalHashEmbeddingFunction(),
    )
    collection.add(
        ids=["bandeja", "sopa"],
        documents=["Bandeja paisa con arroz y frijoles", "Sopa de verduras"],
    )

    results = collection.query(
        query_texts=["bandeja paisa"],
        n_results=1,
        include=["documents"],
    )

    assert results["ids"][0] == ["bandeja"]
    assert "Bandeja paisa" in results["documents"][0][0]


def test_full_menu_request_returns_every_chroma_menu_item(monkeypatch):
    client = chromadb.EphemeralClient()
    collection = client.create_collection(
        name="full-menu-test",
        embedding_function=LocalHashEmbeddingFunction(),
    )
    menu = menu_documents()
    collection.add(
        ids=[doc_id for doc_id, _ in menu],
        documents=[doc.page_content for _, doc in menu],
        metadatas=[doc.metadata for _, doc in menu],
    )

    monkeypatch.setattr(retriever, "COLLECTIONS", {"Menu": lambda: []})
    monkeypatch.setattr(retriever, "get_collection", lambda name: collection)

    response = retriever.ask_popy_bot("Muéstrame el menú completo")

    assert response.count("Plato del menú:") == 15
    assert "Bandeja Paisa" in response
    assert "Merengón" in response
