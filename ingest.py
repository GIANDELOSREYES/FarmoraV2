# ingest.py
# Builds Farmora's knowledge base (the vector_db/ folder) from the
# farming documents.
#
# Run:   python ingest.py
#
# The document is already organised into sections. Each section starts
# with a context line such as:
#   [Topic: Rice Production | Subject: rice | Document: Planting Guide
#    for Hybrid Rice | Section: Irrigation | Chunk: planting-guide-...-002]
#
# Two ChromaDB collections are stored:
#   - SECTIONS: every section, whole. These are what the model reads.
#   - PASSAGES: each section cut into small overlapping passages.
#     These are what the search compares the question with.
#
# Why two? The embedding model only reads the first 128 tokens
# (about 400-500 characters) of a text and ignores the rest, but many
# sections are longer than that. Searching small passages means every
# part of a section can be found; giving the model the whole section
# means it gets the full steps and details, not a cut-off piece.

import re

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter


# ---------------------------------------------------------------
# Settings (retrieve.py uses the same ones)
# ---------------------------------------------------------------

DOCUMENT_FILE = "documents/farmora_knowledge_base_structured.md"
VECTOR_DB_DIR = "vector_db"
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


# The embedding model only reads the first 128 tokens of a text, and
# each passage also starts with its context line, so passages are kept
# short. (A second setting of 600 used to override this, so the end of
# every passage was cut off and could never be found by the search.)
PASSAGE_SIZE = 400      # characters of section text per passage
PASSAGE_OVERLAP = 80    # characters shared by neighbouring passages

PASSAGES_COLLECTION = "farmora_passages"
SECTIONS_COLLECTION = "farmora_sections"

# Cosine distance gives relevance scores between 0 and 1
COLLECTION_SETTINGS = {"hnsw:space": "cosine"}

HEADER_PATTERN = re.compile(r"^\[(Topic:.*?)\]\s*$", re.MULTILINE)

# The leaflets end with reference lists, office addresses and social
# media links. They are not farming information, so they are left out
# of the knowledge base (otherwise "fun facts" questions found them).
WEB_LINK = re.compile(r"\bhttps?://\s*\S+|\bwww\.\S+", re.IGNORECASE)
JUNK_LINE = re.compile(
    r"follow us|like us on|find and follow|facebook|instagram|twitter|"
    r"@\w|e-?mail|telefax|tel\. no|telephone|website|"
    r"bsu compo?u?n?d|la trinidad, benguet|"
    r"excellent extension|beyond boundaries|^\s*ati[ -]car\s*$|"
    r"module writer|prepared by|lifted .{0,40}from|retrieved? .{0,40}(?:from|on)\b|"
    r"^\s*(?:-\s*)?references?\s*:|"
    # Citations: "Gill, M. S., Singh, J. P. ... (2009)." or "... 2009. A manual ..."
    r"^\s*(?:-\s*)?(?:\d+\.\s*)?[A-Z][\w'\-]+,\s*(?:[A-Z]\.\s*)+.{0,200}\b(?:19|20)\d{2}\b|"
    r"\((?:19|20)\d{2}\)\.\s|\bpp\.\s*\d|journal of|\bvol\.\s*\d|"
    r"printing|edition\b|isbn|reproduced by|^\s*(?:-\s*)?source\s*:|photo from|"
    r"subject matter specialist|focal person|agriculturist\b|"
    r"agricultural training institute|benguet state university|^\s*https?:?/*\s*$|"
    r"^\s*#\w+\s*$|\b\d{4},\s*benguet|module by\b",
    re.IGNORECASE
)
# Longer lines are usually farming text with a citation somewhere in
# them, so they are only dropped when the reference starts near the
# beginning of the line
JUNK_LINE_LENGTH = 300
JUNK_START = 150
PHONE_NUMBER = re.compile(r"\s*;?\s*\(0\d{2}\)\s*\d{3}-?\d{4}")

# Inside farming text: "(Lizotte et al., 2015)" and "Prepared by: ..."
INLINE_CITATION = re.compile(
    r"\s*\([^()]*(?:et al\.|journal|\b(?:19|20)\d{2}\b)[^()]*\)", re.IGNORECASE
)
CREDIT = re.compile(r"\s*(?:döc\s*)?prepared by\s*:?.*$", re.IGNORECASE)


def clean_body(text):
    # Removes reference, contact and social-media lines, and web links,
    # citations and credits inside other lines. The farming text itself
    # is not changed.
    lines = []

    for line in text.split("\n"):
        line = CREDIT.sub("", line)

        junk = JUNK_LINE.search(line)
        if junk and (len(line) <= JUNK_LINE_LENGTH or junk.start() < JUNK_START):
            continue

        line = WEB_LINK.sub("", line)
        line = PHONE_NUMBER.sub("", line)
        line = INLINE_CITATION.sub("", line).rstrip()

        # Nothing left, or only a list number such as "1."
        if re.fullmatch(r"[\s\-:.,;()\d]*", line):
            if line.strip() == "":
                lines.append("")
            continue

        lines.append(line)

    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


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
# Step 1: Read the document and split it into its sections
# ---------------------------------------------------------------

def parse_header(header):
    # "Topic: A | Subject: b | Document: C" -> {"topic": "A", ...}
    fields = {}

    for part in header.split("|"):
        if ":" in part:
            key, value = part.split(":", 1)
            fields[key.strip().lower()] = value.strip()

    return fields


def read_sections(path):
    with open(path, encoding="utf-8") as file:
        text = file.read()

    # Two layouts are supported: the structured knowledge base
    # ("# PART 1 — ...", "## 1.3 Rice — Land Preparation") and the older
    # combined file, where every section has a "[Topic: ...]" line
    if HEADER_PATTERN.search(text) is None:
        return read_structured_sections(text)

    # Every section starts with a "### " heading
    blocks = re.split(r"(?m)^(?=### )", text)

    sections = []
    position_in_document = {}

    for block in blocks:
        match = HEADER_PATTERN.search(block)
        if match is None:
            continue   # the catalogue and document introductions

        fields = parse_header(match.group(1))
        document = fields.get("document", "Unknown document")

        # Text after the context line, without "## DOCUMENT" blocks that
        # may follow the last section of a document
        body = block[match.end():]
        body = clean_body(re.split(r"(?m)^#{1,2} ", body)[0])

        # Too little left to be useful (e.g. a section that was only references)
        if len(body) < 40:
            continue

        position = position_in_document.get(document, 0)
        position_in_document[document] = position + 1

        sections.append({
            "id": fields.get("chunk", f"{document}-{position}"),
            "header": "[" + match.group(1) + "]",
            "body": body,
            "topic": fields.get("topic", ""),
            "subject": fields.get("subject", ""),
            "document": document,
            "section": fields.get("section", ""),
            "position": position
        })

    return sections


# ---------------------------------------------------------------
# The structured knowledge base
#
#   # PART 1 — RICE PRODUCTION                  -> topic
#   ## 1.3 Rice — Land Preparation              -> a "document" (shown as a source)
#   ### 1.6.1 Two-split method ...              -> a section of that document
#
# A "##" heading with "###" subsections becomes one section for its
# own text and one for each subsection. Long sections are cut at a
# paragraph into "... (continued)" sections, which the search joins
# back together when it finds one of them.
# ---------------------------------------------------------------

# Front-matter headings kept as reference sections. The others ("About",
# "Instructions for the AI model", "Table of contents") describe the
# file, not farming.
KEEP_FRONT_MATTER = ["CROP QUICK REFERENCE", "ABBREVIATIONS", "CONVENTIONS AND UNITS"]

# Headings left out: they describe the source files, not farming
SKIPPED_HEADINGS = re.compile(r"^\d+\.\d+\s+(?:source documents|known gaps)", re.IGNORECASE)

MAX_SECTION_LENGTH = 3500   # longer sections are cut into "(continued)" parts

# Lines that list sources or contacts rather than farming information
STRUCTURED_JUNK_LINE = re.compile(
    r"^\s*(?:-\s*)?(?:\*\*)?sources?\s*:|^\s*(?:-\s*)?\*\*contact\b|"
    r"^\s*all published by\b",
    re.IGNORECASE
)
EMAIL = re.compile(r"[;,]?\s*[\w.+-]+@[\w-]+\.[\w.]+")


def clean_structured_body(text):
    lines = []
    for line in text.split("\n"):
        if STRUCTURED_JUNK_LINE.search(line):
            continue
        line = WEB_LINK.sub("", line)
        line = PHONE_NUMBER.sub("", line)
        line = EMAIL.sub("", line).rstrip()
        if line.strip() in ("---", "***"):
            continue
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def heading_parts(heading):
    # "1.3 Rice — Land Preparation" -> ("1.3", "Rice — Land Preparation")
    match = re.match(r"^(\d+(?:\.\d+)*)\s+(.*)$", heading.strip())
    if match:
        return match.group(1), match.group(2).strip()
    return "", heading.strip()


def short_subject(title):
    # "Rice — Land Preparation" -> "rice"
    # "Organic Poultry (Chicken) Raising" -> "organic poultry raising"
    subject = re.split(r"\s+[—–-]\s+", title)[0]
    subject = re.sub(r"\s*\([^)]*\)", "", subject)
    return " ".join(subject.split()).lower()


def topic_name(part_heading):
    # "PART 1 — RICE PRODUCTION" -> "Rice Production"
    name = re.sub(r"^PART\s+\d+\s*[—–-]\s*", "", part_heading.strip(), flags=re.IGNORECASE)
    name = re.sub(r"\s*\([^)]*\)", "", name)
    return name.title().replace(" And ", " and ")


def split_long(body):
    # Cuts a long section at paragraph breaks (or line breaks) into
    # pieces of at most MAX_SECTION_LENGTH characters
    if len(body) <= MAX_SECTION_LENGTH:
        return [body]

    pieces = []
    current = ""
    blocks = re.split(r"\n\s*\n", body)
    if max(len(block) for block in blocks) > MAX_SECTION_LENGTH:
        blocks = body.split("\n")

    for block in blocks:
        joiner = "\n\n" if "\n\n" in body else "\n"
        if current and len(current) + len(block) + 2 > MAX_SECTION_LENGTH:
            pieces.append(current.strip())
            current = block
        else:
            current = current + joiner + block if current else block
    if current.strip():
        pieces.append(current.strip())
    return pieces


def read_structured_sections(text):
    sections = []
    position_in_document = {}

    topic = "Reference"
    document = None     # the current "##" heading, e.g. "1.3 Rice — Land Preparation"
    subject = ""
    in_front_matter = True

    def add_section(name, body, heading_number):
        body = clean_structured_body(body)
        if document is None or len(body) < 40:
            return

        for index, piece in enumerate(split_long(body)):
            section_name = name if index == 0 else f"{name} (continued)"
            position = position_in_document.get(document, 0)
            position_in_document[document] = position + 1

            section_id = "kb-" + (heading_number or re.sub(r"\W+", "-", document.lower())).replace(".", "-")
            if index > 0:
                section_id = f"{section_id}-part{index + 1}"
            if section_id in {section["id"] for section in sections}:
                section_id = f"{section_id}-{position}"

            header = (f"[Topic: {topic} | Subject: {subject} | Document: {document} | "
                      f"Section: {section_name}]")
            sections.append({
                "id": section_id,
                "header": header,
                "body": piece,
                "topic": topic,
                "subject": subject,
                "document": document,
                "section": section_name,
                "position": position
            })

    # Split at every heading; each block starts with its heading line
    blocks = re.split(r"(?m)^(?=#{1,3} )", text)

    for block in blocks:
        first_line, _, body = block.partition("\n")
        match = re.match(r"^(#{1,3})\s+(.*)$", first_line)
        if match is None:
            continue
        level, heading = len(match.group(1)), match.group(2).strip()

        if level == 1:
            if re.match(r"^PART\s+\d+", heading, re.IGNORECASE):
                in_front_matter = False
                topic = topic_name(heading)
                document = None
            continue

        if level == 2:
            number, title = heading_parts(heading)

            if in_front_matter:
                if heading.upper() in KEEP_FRONT_MATTER:
                    document = heading.capitalize()
                    subject = "reference"
                    topic = "Reference"
                    add_section(document, body, "")
                else:
                    document = None
                continue

            if SKIPPED_HEADINGS.match(heading):
                document = None
                continue

            document = heading
            subject = short_subject(title)

            # "Rice — Land Preparation" -> section "Land Preparation"
            # "Tomato (container/home garden)" -> section "Tomato" (overview)
            parts = re.split(r"\s+[—–]\s+", title, maxsplit=1)
            section_name = parts[1] if len(parts) == 2 else re.sub(r"\s*\([^)]*\)", "", title)
            add_section(section_name, body, number)
            continue

        # level 3: a subsection of the current "##" heading
        if document is None:
            continue
        number, title = heading_parts(heading)

        # Under "6.5 Urban Crop Guides" each subsection is its own crop
        if re.search(r"\bguides?\b", document, re.IGNORECASE):
            subject = short_subject(title)
        add_section(title, body, number)

    return sections


# ---------------------------------------------------------------
# Step 2: Cut each section into small passages for searching
# ---------------------------------------------------------------

def make_documents(sections):
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=PASSAGE_SIZE,
        chunk_overlap=PASSAGE_OVERLAP
    )

    section_documents = []
    passage_documents = []

    for section in sections:
        metadata = {
            "section_id": section["id"],
            "topic": section["topic"],
            "subject": section["subject"],
            "document": section["document"],
            "section": section["section"],
            "position": section["position"]
        }

        section_documents.append(Document(
            page_content=section["body"],
            metadata=metadata
        ))

        # Each passage starts with the context line, so a passage about
        # "Land Preparation" still says it is about hybrid rice
        for piece in splitter.split_text(section["body"]):
            passage_documents.append(Document(
                page_content=section["header"] + "\n" + piece,
                metadata=metadata
            ))

    return section_documents, passage_documents


# ---------------------------------------------------------------
# Step 3: Store everything in ChromaDB
# ---------------------------------------------------------------

def rebuild_collection(name, documents, embedding_model, ids=None):
    # Start from an empty collection. (Before, running ingest.py twice
    # stored every chunk twice, so searches returned duplicates.)
    old = open_collection(name, embedding_model)
    old.delete_collection()

    store = open_collection(name, embedding_model)

    batch_size = 500
    for start in range(0, len(documents), batch_size):
        batch_ids = None
        if ids is not None:
            batch_ids = ids[start:start + batch_size]
        store.add_documents(documents[start:start + batch_size], ids=batch_ids)

    return store


def remove_old_collection(embedding_model):
    # Farmora v1 stored its chunks in the default "langchain" collection
    try:
        Chroma(
            persist_directory=VECTOR_DB_DIR,
            embedding_function=embedding_model
        ).delete_collection()
    except Exception:
        pass


def main():
    sections = read_sections(DOCUMENT_FILE)

    if len(sections) == 0:
        print(f"\nNo sections were found in {DOCUMENT_FILE}.")
        print("Sections must start with \"## \" headings under \"# PART ...\" headings,")
        print("or have a \"[Topic: ... | Document: ... | Section: ...]\" line.")
        print("The knowledge base was not changed.")
        return

    section_documents, passage_documents = make_documents(sections)

    documents_found = sorted({section["document"] for section in sections})
    lengths = sorted(len(section["body"]) for section in sections)

    print("\nDocuments:", len(documents_found))
    print("Sections: ", len(sections),
          f"(shortest {lengths[0]}, longest {lengths[-1]} characters)")
    print("Passages: ", len(passage_documents))

    print("\nExample passage:\n")
    print(passage_documents[0].page_content)

    embedding_model = load_embedding_model()

    remove_old_collection(embedding_model)

    section_ids = [section["id"] for section in sections]
    rebuild_collection(SECTIONS_COLLECTION, section_documents, embedding_model, section_ids)
    rebuild_collection(PASSAGES_COLLECTION, passage_documents, embedding_model)

    print("\nSuccessfully stored the knowledge base in ChromaDB!")


if __name__ == "__main__":
    main()
