# ingest.py
# Builds Farmora's knowledge base (the vector_db/ folder) from
# documents/farmora_chunks.json, which build_chunks.py makes from the
# knowledge base text file.
#
# Run:   python build_chunks.py     (once, or after the knowledge base changes)
#        python ingest.py
#
# Two ChromaDB collections are stored:
#   - PASSAGES: the small chunks. The search compares the question
#     with these. Each one is a short context line + the chunk text,
#     small enough for the embedding model to read completely.
#   - SECTIONS: every section, whole. These are what the AI reads.

import json

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings


# ---------------------------------------------------------------
# Settings (retrieve.py uses the same ones)
# ---------------------------------------------------------------

DOCUMENT_FILE = "documents/farmora_chunks.json"
VECTOR_DB_DIR = "vector_db"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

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
# Step 1: Read the chunks and sections made by build_chunks.py
# ---------------------------------------------------------------

def topic_number(section_id):
    # "4.5.3" -> "4.5"   (the topic a subsection belongs to)
    return ".".join(section_id.split(".")[:2])


def make_metadata(record, position):
    # The labels retrieve.py uses:
    #   document   -> shown as the answer's source, e.g. "4.5 Tomato Production (...)"
    #   section    -> the subtopic, e.g. "Tomato Planting"
    #   subject    -> the crop or animal, used to keep answers on the right crop
    #   topic      -> the part of the knowledge base, e.g. "Vegetable Crop Production"
    #   position   -> order of the section inside its topic
    #   section_id -> joins a passage to its whole section
    crop = record["crop"]
    return {
        "section_id": "kb-" + record["section_id"].replace(".", "-"),
        "document": topic_number(record["section_id"]) + " " + record["topic"],
        "section": record["subtopic"] or record["topic"],
        "subject": crop.lower() if crop else record["topic"].lower(),
        "topic": record["domain"],
        "content_type": record["content_type"],
        "crop": crop,
        "position": position,
    }


def read_documents(path):
    with open(path, encoding="utf-8") as file:
        data = json.load(file)

    section_documents, section_ids = [], []
    metadata_by_section = {}
    position_in_topic = {}

    for record in data["sections"]:
        number = topic_number(record["section_id"])
        position = position_in_topic.get(number, 0)
        position_in_topic[number] = position + 1

        metadata = make_metadata(record, position)
        metadata_by_section[record["section_id"]] = metadata

        section_documents.append(Document(page_content=record["content"], metadata=metadata))
        section_ids.append(metadata["section_id"])

    passage_documents, passage_ids = [], []
    for chunk in data["chunks"]:
        metadata = dict(metadata_by_section[chunk["section_id"]])
        metadata["chunk_id"] = chunk["chunk_id"]
        passage_documents.append(Document(page_content=chunk["embed_text"], metadata=metadata))
        passage_ids.append(chunk["chunk_id"])

    return section_documents, section_ids, passage_documents, passage_ids


# ---------------------------------------------------------------
# Step 2: Store everything in ChromaDB
# ---------------------------------------------------------------

def rebuild_collection(name, documents, embedding_model, ids):
    # Start from an empty collection, so running ingest.py twice
    # doesn't store everything twice
    old = open_collection(name, embedding_model)
    old.delete_collection()

    store = open_collection(name, embedding_model)

    batch_size = 500
    for start in range(0, len(documents), batch_size):
        store.add_documents(documents[start:start + batch_size], ids=ids[start:start + batch_size])

    return store


def main():
    try:
        section_documents, section_ids, passage_documents, passage_ids = read_documents(DOCUMENT_FILE)
    except FileNotFoundError:
        print(f"\n{DOCUMENT_FILE} was not found. Run: python build_chunks.py")
        print("The knowledge base was not changed.")
        return

    print("\nSections:", len(section_documents))
    print("Passages:", len(passage_documents))
    print("\nExample passage:\n")
    print(passage_documents[0].page_content)

    embedding_model = load_embedding_model()

    rebuild_collection(SECTIONS_COLLECTION, section_documents, embedding_model, section_ids)
    rebuild_collection(PASSAGES_COLLECTION, passage_documents, embedding_model, passage_ids)

    print("\nSuccessfully stored the knowledge base in ChromaDB!")


if __name__ == "__main__":
    main()