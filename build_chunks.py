# build_chunks.py
# Loads the FARMORA knowledge base text file with TextLoader, cleans the text,
# splits every section with RecursiveCharacterTextSplitter, and saves the
# chunks and whole sections with their labels to documents/farmora_chunks.json.
#
# Run:   python build_chunks.py

import json
import re

from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from transformers import AutoTokenizer

TEXT_FILE = "documents/farmora_knowledge_base.txt"
OUTPUT_FILE = "documents/farmora_chunks.json"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

CHUNK_TOKENS = 210     # content tokens per chunk (the context line is added on top)
OVERLAP_TOKENS = 40    # tokens repeated between neighbouring chunks of one section
MAX_TOKENS = 256       # all-MiniLM-L6-v2 ignores everything after this

SECTION_START = "[KNOWLEDGE BASE:"
HEADER_LINE = re.compile(r"^\[([A-Z ]+): (.*)\]$")
SECTION_HEADING = re.compile(r"^\d+(?:\.\d+)+ \S")          # "4.3.2 Ampalaya ..." shown above each section
PART_BANNER = re.compile(r"^(?:PART \d+ - .+|FARMORA AGRICULTURE KNOWLEDGE BASE)$")
DIVIDER = re.compile(r"^[=-]{10,}$")    # "=====" and "-----" lines in the .txt
LIST_START = re.compile(r"^(?:- |\d+\. )")
# A paragraph that starts with a label, e.g. "Composition: ..." or "Use: ..."
LABEL_START = re.compile(r"^[A-Z][A-Za-z0-9 ,/()'-]{0,45}:(?: |$)")


# ---------------------------------------------------------------
# Step 1: Load the text file
# ---------------------------------------------------------------

def load_text():
    # TextLoader reads the whole file as one document
    documents = TextLoader(TEXT_FILE, encoding="utf-8").load()
    return documents[0].page_content

# ---------------------------------------------------------------
# Step 2: Clean the layout lines (part titles, dividers, headings)
# ---------------------------------------------------------------

def clean_lines(text):
    raw_lines = [line.strip() for line in text.split("\n")]
    raw_lines = [line for line in raw_lines if line]      # drop empty lines

    lines = []
    for index, line in enumerate(raw_lines):
        if PART_BANNER.match(line) or DIVIDER.match(line):
            continue
        next_line = raw_lines[index + 1] if index + 1 < len(raw_lines) else ""
        # The visible section heading ("4.3.2 Ampalaya ...") sits right above
        # "[KNOWLEDGE BASE:". Only drop it there: other lines can also start
        # with a number, e.g. a wrapped "10.87 kg/ha."
        if SECTION_HEADING.match(line) and next_line.startswith(SECTION_START):
            continue
        lines.append(line)
    return lines


def join_wrapped(lines):
    # A long line may be wrapped. A line that doesn't start a new list item,
    # label, header or "CONTENT:" is the rest of the line before it.
    joined = []
    for line in lines:
        new_item = (LIST_START.match(line) or LABEL_START.match(line)
                    or line.startswith("[") or line == "CONTENT:"
                    or (joined and joined[-1] == "CONTENT:") or not joined)
        if new_item:
            joined.append(line)
        else:
            joined[-1] = joined[-1] + " " + line
    return joined


# ---------------------------------------------------------------
# Step 3: Split into sections and read each header
# ---------------------------------------------------------------

def read_sections(lines):
    sections, current = [], None
    for line in lines:
        if line.startswith(SECTION_START):
            current = {"header": {}, "content": []}
            sections.append(current)
        if current is None:
            continue
        match = HEADER_LINE.match(line)
        if match and not current["content"]:
            current["header"][match.group(1)] = match.group(2)
        elif line != "CONTENT:":
            current["content"].append(line)
    return sections


# ---------------------------------------------------------------
# Step 4: Split each section's content into chunks
# ---------------------------------------------------------------

def make_splitter(tokenizer):
    return RecursiveCharacterTextSplitter.from_huggingface_tokenizer(
        tokenizer,
        chunk_size=CHUNK_TOKENS,
        chunk_overlap=OVERLAP_TOKENS,
        separators=["\n", ". ", "; ", " "],   # list items first, then sentences
    )


def breadcrumb(header):
    parts = [header["DOMAIN"], header["TOPIC"]]
    if header.get("SUBTOPIC"):
        parts.append(header["SUBTOPIC"])
    return " > ".join(parts)


def full_header(header):
    order = ["KNOWLEDGE BASE", "DOMAIN", "TOPIC", "SECTION ID", "SUBTOPIC", "CONTENT TYPE", "CROP", "ANIMAL"]
    return "\n".join(f"[{key}: {header[key]}]" for key in order if key in header)


def build_chunks(sections, splitter, count_tokens):
    chunks = []
    for section in sections:
        header = section["header"]
        content = "\n".join(section["content"])
        crumb = breadcrumb(header)

        for index, piece in enumerate(splitter.split_text(content), start=1):
            embed_text = crumb + "\n" + piece
            chunks.append({
                "chunk_id": "kb-" + header["SECTION ID"].replace(".", "-") + f"-{index:02d}",
                "section_id": header["SECTION ID"],
                "domain": header["DOMAIN"],
                "topic": header["TOPIC"],
                "subtopic": header.get("SUBTOPIC", ""),
                "content_type": header["CONTENT TYPE"],
                "crop": header.get("CROP", header.get("ANIMAL", "")),
                "embed_text": embed_text,
                "full_text": full_header(header) + "\nCONTENT:\n" + piece,
                "tokens": count_tokens(embed_text),
            })
    return chunks


def section_records(sections):
    # Whole sections (no overlap), for the collection the AI reads from
    records = []
    for section in sections:
        header = section["header"]
        records.append({
            "section_id": header["SECTION ID"],
            "domain": header["DOMAIN"],
            "topic": header["TOPIC"],
            "subtopic": header.get("SUBTOPIC", ""),
            "content_type": header["CONTENT TYPE"],
            "crop": header.get("CROP", header.get("ANIMAL", "")),
            "content": "\n".join(section["content"]),
            "full_text": full_header(header) + "\nCONTENT:\n" + "\n".join(section["content"]),
        })
    return records


# ---------------------------------------------------------------
# Step 5: Check the result
# ---------------------------------------------------------------

def check(chunks, sections):
    ids = [chunk["chunk_id"] for chunk in chunks]
    assert len(ids) == len(set(ids)), "duplicate chunk_id"

    too_long = [chunk["chunk_id"] for chunk in chunks if chunk["tokens"] > MAX_TOKENS]
    assert not too_long, f"over {MAX_TOKENS} tokens: {too_long}"

    # Every sentence of the content must be found in some chunk
    # (a long paragraph may be split across two chunks, so whole lines aren't compared)
    all_text = " ".join(" ".join(chunk["embed_text"].split()) for chunk in chunks)
    missing = [sentence for section in sections for line in section["content"]
               for sentence in re.split(r"(?<=\.) ", line)
               if " ".join(sentence.split()) not in all_text]
    assert not missing, f"{len(missing)} sentences missing, e.g. {missing[:2]}"


def main():
    sections = read_sections(join_wrapped(clean_lines(load_text())))

    tokenizer = AutoTokenizer.from_pretrained(EMBEDDING_MODEL)
    def count_tokens(text):
        return len(tokenizer.encode(text))

    chunks = build_chunks(sections, make_splitter(tokenizer), count_tokens)
    check(chunks, sections)

    output = {"sections": section_records(sections), "chunks": chunks}
    with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)

    longest = max(chunk["tokens"] for chunk in chunks)
    print(f"Sections: {len(sections)}  Chunks: {len(chunks)}  Longest: {longest} tokens")
    print(f"Saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()