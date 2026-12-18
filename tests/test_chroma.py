import chromadb

from app.data.chroma_client import LocalHashEmbeddingFunction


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
