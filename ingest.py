# ingest.py
#
#
# Two ChromaDB collections are stored:


from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings


# ---------------------------------------------------------------
# Settings (retrieve.py uses the same ones)
# ---------------------------------------------------------------

VECTOR_DB_DIR = "vector_db"

PASSAGES_COLLECTION = "farmora_passages"
SECTIONS_COLLECTION = "farmora_sections"

# Cosine distance gives relevance scores between 0 and 1
COLLECTION_SETTINGS = {"hnsw:space": "cosine"}


def load_embedding_model():
    return HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        encode_kwargs={"normalize_embeddings": True}
    )


def open_collection(name, embedding_model):
    return Chroma(
        collection_name=name,
        persist_directory=VECTOR_DB_DIR,
        embedding_function=embedding_model,
        collection_metadata=COLLECTION_SETTINGS
    )


# ---------------------------------------------------------------
# ---------------------------------------------------------------





    with open(path, encoding="utf-8") as file:








# ---------------------------------------------------------------
# ---------------------------------------------------------------

    old = open_collection(name, embedding_model)
    old.delete_collection()

    store = open_collection(name, embedding_model)

    batch_size = 500
    for start in range(0, len(documents), batch_size):

    return store


    try:
        print("The knowledge base was not changed.")
        return

    print("Passages:", len(passage_documents))
    print("\nExample passage:\n")
    print(passage_documents[0].page_content)

    embedding_model = load_embedding_model()

    rebuild_collection(SECTIONS_COLLECTION, section_documents, embedding_model, section_ids)

    print("\nSuccessfully stored the knowledge base in ChromaDB!")


if __name__ == "__main__":
    main()