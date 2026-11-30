# retrieve.py
# Farmora's RAG engine. Answers come only from the farming documents.
#
# Steps for every question:
#   1. Rewrite a follow-up question so it makes sense on its own
#      ("what about the second step?"). Only the search uses this.
#   2. Add the documents' words for crops and animals named in Filipino
#      or in other words ("kamatis" -> "tomato", "pigery" -> "hog").
#   3. Search the small passages, score each section by its best
#      passage, and keep only sections close to the best match and
#      about the crop or animal the user named.
#   4. The AI writes a clear answer from those sections only.
#   5. Every sentence it writes is checked against the sections
#      (grounding.py). Sentences the sections don't support are never
#      shown. The documents that support the shown sentences are the
#      answer's sources.
#
# If the AI (Ollama) isn't running, Farmora shows the sections
# themselves instead.
#
# Run "python retrieve.py" to try it in the terminal.

import json
import random
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from grounding import GroundingChecker, StreamingChecker, farming_words, is_filipino
from ingest import (
    DOCUMENT_FILE,
    PASSAGES_COLLECTION,
    SECTIONS_COLLECTION,
    load_embedding_model,
    open_collection
)


# ---------------------------------------------------------------
# Settings
# ---------------------------------------------------------------

# Scores go from 0 (unrelated) to 1 (same meaning). Questions the
# documents answer score about 0.50-0.85, unrelated questions below 0.47.
PASSAGES_TO_SEARCH = 40        # passages compared with each question
MIN_RELEVANCE = 0.48           # below this, the documents can't answer
SCORE_WINDOW = 0.08            # keep sections close to the best match
MAX_SECTIONS = 4               # most sections given to the AI
MAX_ANSWER_CHARACTERS = 7000   # most document text given to the AI

# Heading match: a section whose heading shares a rare word with the
# question ("What is fertigation?" -> "7.10 Fertigation") counts as
# relevant even when the embedding model scores it low
RARE_HEADING_WORD = 4              # a heading word in at most this many sections
HEADING_MATCH_SCORE = 0.52         # score given to a heading match
MIN_HEADING_MATCH_RELEVANCE = 0.30 # its meaning must still be at least this close

# The AI that writes the answers (built from the Modelfile)
MODEL_NAME = "farming-guide"
CONTEXT_WINDOW = 8192          # tokens the AI can read
MAX_ANSWER_TOKENS = 1500       # longest answer

# How much of the conversation is used to understand a follow-up question
HISTORY_FOR_REWRITE = 6        # messages
HISTORY_ANSWER_LENGTH = 400    # characters kept from each earlier answer

# Sent to the browser after the answer, followed by the list of
# documents used (must match script.js)
SOURCES_MARKER = "[[FARMORA_SOURCES]]"

# When the documents can't answer, Farmora asks the user to say more
# instead of just refusing. Their reply is read together with the
# earlier question (rewrite_question), so "it's for my tomatoes" works.
# is_refusal() and script.js look for NO_INFO_START at the start.
NO_INFO_START = "I couldn't find that in my farming guides"
NO_INFO_ANSWER = (
    NO_INFO_START + ". Can you tell me a bit more about what you'd like to know? "
    "For example, which crop or animal it's about, and what you're trying "
    "to do or what problem you're seeing."
)

# The exact sentence the AI is told to reply with when the sections
# don't answer the question (Farmora then shows NO_INFO_ANSWER)
MODEL_REFUSAL = "I'm sorry, but I do not have sufficient information to answer your question."

# Shown before the sections themselves when the AI isn't running
ANSWER_OPENING = "Here is what Farmora's farming guides say:\n\n"

# Suggested after a refusal, so the user has questions that work
REDIRECT_SUGGESTIONS = 3

GREETING_ANSWER = (
    "Hello! I'm Farmora, your farming guide. Ask me about rice, corn, "
    "vegetables, strawberry, composting, organic concoctions, or raising "
    "hogs, chickens, goats and sheep, and I'll show you what the farming "
    "guides say."
)

THANKS_ANSWER = "You're welcome! Let me know if you have another farming question."

GREETING_PATTERN = re.compile(
    r"^(hi|hello|hey|good (morning|afternoon|evening|day)|kumusta|musta)\b[\s!.,?]*(farmora)?[\s!.]*$",
    re.IGNORECASE
)
THANKS_PATTERN = re.compile(
    r"^(thanks|thank you|thank you so much|salamat|ok|okay|great|nice)[\s!.,]*(farmora)?[\s!.]*$",
    re.IGNORECASE
)

# Profanity: Farmora stays calm instead of refusing or copying the words.
# Whole words only, so words like "shiitake" are not matched.
PROFANE_WORDS = [
    # English
    r"fuck\w*", r"motherfuck\w*", r"shit", r"shitty", r"bullshit", r"bitch\w*",
    r"bastards?", r"assholes?", r"dickhead", r"damn\w*", r"crap", r"crappy",
    r"wtf", r"stfu", r"pissed", r"screw you",
    # Filipino
    r"putang ?ina\w*", r"tang ?ina\w*", r"kingina", r"puta", r"gago", r"gaga",
    r"ulol", r"bobo", r"tanga", r"punyeta", r"pakshet", r"tarantado"
]
PROFANITY_PATTERN = re.compile(r"\b(" + "|".join(PROFANE_WORDS) + r")\b", re.IGNORECASE)

# Reply when the message is only frustration or insults
CALM_ANSWER = (
    "I can tell you're frustrated, and that's completely understandable. "
    "Farming problems can be stressful. Let's take it one step at a time.\n\n"
    "Tell me what's happening: the crop or animal, what you're seeing, "
    "and when it started, and I'll find what the farming guides say."
)

# Added before the answer when a farming question includes profanity
CALM_OPENING = "I understand this is frustrating. Let's work through it together.\n\n"

# Questions shown on the welcome screen (4 are picked at random).
# Every one of these is answered by the documents.
STARTER_QUESTIONS = [
    "How do I prepare the land for hybrid rice?",
    "What are the symptoms of nitrogen deficiency in rice?",
    "How do I make compost at home?",
    "What is green manuring and what are its benefits?",
    "How do I grow strawberry runners?",
    "What are the benefits of an integrated farming system?",
    "How do I grow tomatoes?",
    "What is mokusaku and how is it used?",
    "How do I raise organic chickens?",
    "How can I prevent African swine fever?"
]

# Crops and animals: (words a user may type, words the documents use).
# Longer names come first, so "sweet potato" is found before "potato".
CROP_GROUPS = [
    # Animals
    (["pig", "piggery", "pigery", "baboy", "hog", "swine"], ["hog", "swine", "pig", "piggery"]),
    (["chicken", "manok", "poultry"], ["chicken", "poultry"]),
    (["goat", "kambing"], ["goat"]),
    (["sheep", "tupa"], ["sheep"]),
    (["duck", "itik", "pato"], ["duck"]),
    (["cattle", "cow", "baka"], ["cattle", "cow"]),
    (["carabao", "kalabaw"], ["carabao"]),
    (["fish", "tilapia", "bangus", "isda"], ["fish", "tilapia", "bangus"]),
    (["shrimp", "hipon"], ["shrimp"]),
    (["rabbit", "kuneho"], ["rabbit"]),
    (["bee", "honey"], ["bee", "honey"]),
    # Crops
    (["sweet potato", "camote", "kamote"], ["sweet potato", "camote"]),
    (["cassava", "kamoteng kahoy"], ["cassava"]),
    (["bitter gourd", "ampalaya", "amplaya"], ["ampalaya", "bitter gourd"]),
    (["string bean", "sitaw"], ["sitaw", "asparagus bean"]),
    (["snap bean", "baguio beans"], ["snap bean"]),
    (["rice", "palay"], ["rice", "palay"]),
    (["corn", "mais", "maize"], ["corn", "maize"]),
    (["tomato", "kamatis"], ["tomato"]),
    (["eggplant", "talong"], ["eggplant", "talong"]),
    (["squash", "kalabasa"], ["squash", "kalabasa"]),
    (["pechay"], ["pechay"]),
    (["cabbage", "repolyo"], ["cabbage"]),
    (["okra"], ["okra"]),
    (["sili", "pepper", "chili"], ["pepper", "sili"]),
    (["strawberry", "strawberries"], ["strawberry", "strawberries"]),
    (["potato", "patatas"], ["potato"]),
    (["kangkong"], ["kangkong"]),
    (["lettuce"], ["lettuce"]),
    (["onion", "sibuyas"], ["onion"]),
    (["garlic", "bawang"], ["garlic"]),
    (["coffee", "kape"], ["coffee"]),
    (["mango", "mangga"], ["mango"]),
    (["banana", "saging"], ["banana"]),
    (["coconut", "niyog"], ["coconut"]),
    (["cacao"], ["cacao"]),
    (["papaya"], ["papaya"]),
    (["pineapple", "pinya"], ["pineapple"]),
    (["calamansi"], ["calamansi"]),
    (["durian"], ["durian"]),
    (["lanzones"], ["lanzones"]),
    (["rambutan"], ["rambutan"]),
    (["avocado"], ["avocado"]),
    (["carrot"], ["carrot"]),
    (["mushroom"], ["mushroom"]),
]

# "rice hull", "corn stover" or "coconut water" are farm materials,
# not questions about growing rice, corn or coconut
MATERIAL_PATTERN = re.compile(
    r"\b(?:rice|palay|corn|mais|maize|coconut|niyog|banana|saging|coffee|kape)\s+"
    r"(?:hulls?|husks?|straw|bran|stover|cobs?|water|wash|meat|oil|bracts?|"
    r"trunks?|stalks?|peels?|grounds|shells?|coir|dust)\b",
    re.IGNORECASE
)

# Filipino farming words, so Filipino questions find English sections
FILIPINO_WORDS = [
    (r"magtanim|pagtatanim|itanim|tanim", "plant grow"),
    (r"mag-?alaga|pag-?aalaga|alagaan", "raise care"),
    (r"pataba|abono", "fertilizer"),
    (r"peste|insekto", "pest insect"),
    (r"sakit", "disease"),
    (r"pag-?ani|anihin|ani", "harvest"),
    (r"lupa", "soil"),
    (r"pagkain|pakain", "feed"),
    (r"binhi|buto", "seed"),
    (r"patubig|tubig|diligan", "water irrigation"),
]

# Other names for things in the documents, added to the search:
# (term, what the documents call it, match upper/lower case exactly).
# The knowledge base's ABBREVIATIONS and "Filipino / Local Names"
# tables are added to these when Farmora starts (load_term_aliases).
EXTRA_TERM_ALIASES = [
    ("mokusaku", "wood vinegar", False),
    ("mokusako", "wood vinegar", False),
]


def table_rows(text, first_header):
    # The rows of the Markdown table whose header starts with first_header
    rows = []
    in_table = False
    for line in text.split("\n"):
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.strip().startswith("|") and cells and cells[0].lower() == first_header.lower():
            in_table = True
            continue
        if in_table:
            if not line.strip().startswith("|"):
                break
            if re.fullmatch(r"[\s|:\-]+", line):
                continue
            if len(cells) >= 2:
                rows.append((cells[0], cells[1]))
    return rows


def load_term_aliases():
    # Reads the ABBREVIATIONS and "Filipino / Local Names" tables of the
    # knowledge base, e.g. "FPJ" -> "Fermented Plant Juice",
    # "Kamote / camote" -> "Sweet potato"
    aliases = list(EXTRA_TERM_ALIASES)
    try:
        with open(DOCUMENT_FILE, encoding="utf-8") as file:
            text = file.read()
    except OSError:
        return aliases

    def clean(value):
        value = re.sub(r"\([^)]*\)", "", value).replace("*", "")
        return " ".join(value.split()).strip(" .;")

    tables = [("Abbreviation", True), ("Local name", False)]
    for first_header, case_sensitive in tables:
        for left, right in table_rows(text, first_header):
            terms = [clean(term) for term in re.split(r"\s*[/,]\s*", left) if clean(term)]
            meanings = [clean(meaning) for meaning in re.split(r"\s*[/,]\s*", clean(right)) if clean(meaning)]
            if not meanings:
                continue
            for index, term in enumerate(terms):
                if len(term) < 3:
                    continue
                # "IMO, FPJ, FFJ" lines up with "Indigenous Microorganisms,
                # Fermented Plant Juice, ..."; otherwise use the whole meaning
                meaning = meanings[index] if len(terms) == len(meanings) else clean(right)
                aliases.append((term, meaning, case_sensitive))
    return aliases


TERM_ALIASES = load_term_aliases()

# Planting-time questions need sections that really give a planting
# time, not wet/dry-season fertilizer or spacing notes
MONTHS = (
    "january|february|march|april|may|june|july|august|september|"
    "october|november|december"
)
SEASONS = r"(?:wet|dry|rainy|rain|summer|winter|cool)"
PLANTING_TIME_QUESTION = re.compile(
    r"\b(?:best\s+(?:season|time|month)s?\s+to\s+(?:plant|grow|sow)|"
    r"when\s+(?:should\s+i\s+|do\s+i\s+|to\s+)?(?:plant|grow|sow)|"
    r"planting\s+(?:season|time|period|month)|"
    r"what\s+(?:season|month)\b.{0,40}\b(?:plant|grow|sow))",
    re.IGNORECASE
)
PLANTING_TIME_EVIDENCE = re.compile(
    rf"\b(?:planting|sowing)\s+(?:is\s+done|should\s+be\s+done|may\s+be\s+done|"
    rf"takes\s+place|is\s+recommended)\b.{{0,100}}(?:{SEASONS}\s+(?:season|months)|{MONTHS})"
    rf"|\b(?:plant|sow)\s+(?:during|in)\s+(?:the\s+)?{SEASONS}\s+(?:season|months)\b"
    rf"|\b(?:ideal|best)\s+planting\s+(?:season|time|period|month)"
    rf"|\bplanting\s+(?:season|calendar|period)\b"
    rf"|\bbest\s+time\s+to\s+plant\b"
    rf"|\bplant(?:ing)?\s+(?:from|between)\s+(?:{MONTHS})\b"
    rf"|\b(?:{MONTHS})\s*(?:-|to|until)\s*(?:{MONTHS})\b",
    re.IGNORECASE
)

# Section names not worth suggesting as a follow-up
SKIPPED_FOLLOW_UP_SECTIONS = re.compile(
    r"introduction|references?|continued|contents|acknowledg|prepared by|"
    r"for more information|contact|source",
    re.IGNORECASE
)
MAX_FOLLOW_UP_NAME = 40


# ---------------------------------------------------------------
# Load the embedding model and the vector database
# ---------------------------------------------------------------

embedding_model = load_embedding_model()

passages = open_collection(PASSAGES_COLLECTION, embedding_model)
sections = open_collection(SECTIONS_COLLECTION, embedding_model)

if len(passages.get(limit=1)["ids"]) == 0:
    print("\n[Farmora] The knowledge base is empty. Run: python ingest.py\n")

# Writes the answers. Low temperature: stay close to the document text.
answer_llm = ChatOllama(
    model=MODEL_NAME,
    temperature=0.1,
    num_ctx=CONTEXT_WINDOW,
    num_predict=MAX_ANSWER_TOKENS,
    keep_alive="30m"
)

# Rewrites follow-up questions for the search (never answers)
helper_llm = ChatOllama(
    model=MODEL_NAME,
    temperature=0,
    num_ctx=CONTEXT_WINDOW,
    num_predict=80,
    keep_alive="30m"
)


def warm_up():
    # Loads both models so the first question doesn't wait for them
    try:
        embedding_model.embed_query("Farmora warm-up")
    except Exception as problem:
        print("\n[Farmora] Could not load the embedding model:", problem, "\n")

    try:
        helper_llm.invoke("Reply with OK.")
        print("\n[Farmora] Ready. Answers come only from the documents.\n")
    except Exception as problem:
        print("\n[Farmora] Ollama isn't reachable, so answers will show the "
              "document sections themselves:", problem, "\n")


# ---------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------

def get_starter_questions():
    return random.sample(STARTER_QUESTIONS, 4)


def get_redirect_questions():
    # Questions the documents answer, suggested after a refusal
    return random.sample(STARTER_QUESTIONS, REDIRECT_SUGGESTIONS)


def is_refusal(answer):
    # The refusal can follow a calm opening line, so it is looked for
    # anywhere. "I'm sorry" is the refusal saved by older versions.
    return NO_INFO_START in answer or answer.strip().startswith("I'm sorry")


def remove_profanity(text):
    # Returns the text without profanity, and whether any was found
    cleaned, count = PROFANITY_PATTERN.subn(" ", text)
    cleaned = " ".join(cleaned.split())
    return cleaned, count > 0


def small_talk_answer(question):
    # Greetings and thanks don't need a document search
    text = question.strip()

    if GREETING_PATTERN.match(text):
        return GREETING_ANSWER
    if THANKS_PATTERN.match(text):
        return THANKS_ANSWER
    return None


def word_in(word, text):
    # True if the word is in the text as a whole word ("hog" or "hogs",
    # but not "hedgehog")
    pattern = r"\b" + re.escape(word) + r"(?:s|es)?\b"
    return re.search(pattern, text, re.IGNORECASE) is not None


def count_word(word, text):
    pattern = r"\b" + re.escape(word) + r"(?:s|es)?\b"
    return len(re.findall(pattern, text, re.IGNORECASE))


def base_section_name(name):
    return re.sub(r"\s*\(continued\)\s*$", "", name, flags=re.IGNORECASE).strip()


# ---------------------------------------------------------------
# Step 1: Understand which crop or animal the question is about
# ---------------------------------------------------------------

def crops_in_question(question):
    # Returns the document words for every crop or animal the question
    # names. Farm materials such as "rice hull" don't count, and a
    # longer name hides the shorter one inside it ("sweet potato" is
    # not also "potato").
    text = MATERIAL_PATTERN.sub(" ", question)

    found = []
    for user_words, document_words in CROP_GROUPS:
        for word in user_words:
            if word_in(word, text):
                found.append(document_words)
                text = re.sub(r"\b" + re.escape(word) + r"(?:s|es)?\b", " ", text,
                              flags=re.IGNORECASE)
                break
    return found


def make_search_question(question):
    # Adds the documents' words to the search:
    #   "what is pigery"           -> "what is pigery hog"
    #   "paano magtanim ng kamatis" -> "... tomato plant grow"
    extra = []

    for document_words in crops_in_question(question):
        if not any(word_in(word, question) for word in document_words):
            extra.append(document_words[0])

    for pattern, english in FILIPINO_WORDS:
        if re.search(r"\b(?:" + pattern + r")\b", question, re.IGNORECASE):
            extra.append(english)

    # "what is mokusaku" -> "... wood vinegar", "what is FPJ" -> "... Fermented Plant Juice"
    for term, meaning, case_sensitive in TERM_ALIASES:
        flags = 0 if case_sensitive else re.IGNORECASE
        if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", question, flags):
            if meaning.lower() not in question.lower() and meaning not in extra:
                extra.append(meaning)

    if len(extra) == 0:
        return question
    return question + " " + " ".join(extra)


def is_about_crops(metadata, text, crops):
    # A section is about the crop if its document, subject or section
    # name names it, or its text mentions it more than once (a hog
    # guide that mentions corn once as feed is not a corn guide)
    if len(crops) == 0:
        return True

    label = " ".join([metadata["document"], metadata["subject"], metadata["section"]])

    for document_words in crops:
        if any(word_in(word, label) for word in document_words):
            return True
        if sum(count_word(word, text) for word in document_words) >= 2:
            return True
    return False


def gives_planting_time(metadata, text):
    if PLANTING_TIME_EVIDENCE.search(text):
        return True
    if re.search(r"planting (?:season|time|calendar|period)", metadata["section"], re.IGNORECASE):
        return re.search(rf"\b(?:{SEASONS}\s+season|{MONTHS})\b", text, re.IGNORECASE) is not None
    return False


# ---------------------------------------------------------------
# Step 2: Find the relevant sections of the documents
# ---------------------------------------------------------------

def build_heading_index():
    # The words of every section's headings ("7.10 Fertigation",
    # "Air layering"), and in how many sections each word appears
    found = sections.get(include=["metadatas"])
    index = []
    counts = {}
    for section_id, metadata in zip(found["ids"], found["metadatas"]):
        words = farming_words(metadata["document"] + " " + metadata["section"])
        index.append((section_id, metadata, words))
        for word in words:
            counts[word] = counts.get(word, 0) + 1
    return index, counts


HEADING_INDEX, HEADING_WORD_COUNTS = build_heading_index()


def heading_matches(search_question):
    # Sections whose headings share a rare word with the question, e.g.
    # "What is fertigation?" -> "7.10 Fertigation". The embedding model
    # scores rare technical words poorly, so these are found here too.
    words = farming_words(search_question)
    matches = {}
    for section_id, metadata, heading_words in HEADING_INDEX:
        shared = [word for word in words & heading_words
                  if HEADING_WORD_COUNTS[word] <= RARE_HEADING_WORD]
        if shared:
            matches[section_id] = len(shared)
    return matches


def search_sections(search_question):
    # Searches the small passages, then scores each section by its
    # best passage. A section whose heading names a rare word of the
    # question is raised to at least HEADING_MATCH_SCORE, if its meaning
    # is not far off (MIN_HEADING_MATCH_RELEVANCE).
    # Returns [(score, metadata)], best first.
    results = passages.similarity_search_with_relevance_scores(
        search_question,
        k=PASSAGES_TO_SEARCH
    )

    matches = heading_matches(search_question)
    if matches:
        # Score the heading matches the search didn't reach
        results = results + passages.similarity_search_with_relevance_scores(
            search_question,
            k=PASSAGES_TO_SEARCH,
            filter={"section_id": {"$in": list(matches)}}
        )

    best = {}

    for document, score in results:
        section_id = document.metadata["section_id"]

        if section_id not in best or score > best[section_id][0]:
            best[section_id] = (score, document.metadata)

    for section_id, shared in matches.items():
        if section_id in best and best[section_id][0] >= MIN_HEADING_MATCH_RELEVANCE:
            score, metadata = best[section_id]
            raised = HEADING_MATCH_SCORE + 0.04 * (shared - 1)
            best[section_id] = (max(score, raised), metadata)

    return sorted(best.values(), key=lambda item: item[0], reverse=True)


def find_neighbours(metadata):
    # The PDFs were converted to text, so one topic sometimes continues
    # into the next section with the same name, e.g. "Land Preparation"
    # followed by "Land Preparation (continued)".
    found = sections.get(
        where={"$and": [
            {"document": metadata["document"]},
            {"position": {"$in": [metadata["position"] - 1, metadata["position"] + 1]}}
        ]}
    )

    neighbours = []
    for neighbour in found["metadatas"]:
        if base_section_name(neighbour["section"]).lower() == base_section_name(metadata["section"]).lower():
            neighbours.append(neighbour)
    return neighbours


def planting_time_sections(ranked, text_by_id):
    # Keeps the found sections that give a planting time. A planting
    # time is often one sentence inside a section about something else
    # (ampalaya's is under "Soil and Climatic Requirements"), so the
    # search may miss it: every section of the matching documents is
    # also checked, and each one found gets its document's best score.
    kept = [(score, metadata) for score, metadata in ranked
            if gives_planting_time(metadata, text_by_id.get(metadata["section_id"], ""))]
    kept_ids = {metadata["section_id"] for _, metadata in kept}

    document_score = {}
    for score, metadata in ranked:
        document_score.setdefault(metadata["document"], score)

    found = sections.get(where={"document": {"$in": list(document_score)}})
    for section_id, metadata, text in zip(found["ids"], found["metadatas"], found["documents"]):
        if section_id not in kept_ids and gives_planting_time(metadata, text):
            kept.append((document_score[metadata["document"]] - 0.01, metadata))
            kept_ids.add(section_id)
            text_by_id[section_id] = text

    return sorted(kept, key=lambda item: item[0], reverse=True)


def find_context(question):
    # Returns the sections to show, as a list of
    # {"document", "section", "subject", "position", "score", "text"}.
    # An empty list means the documents can't answer the question.
    search_question = make_search_question(question)
    crops = crops_in_question(question)
    ranked = search_sections(search_question)

    print("\n========== RETRIEVAL ==========")
    print("Search question:", search_question)
    for score, metadata in ranked[:8]:
        print(f"  {score:.3f}  {metadata['document']} / {metadata['section']}")

    ranked = [(score, metadata) for score, metadata in ranked if score >= MIN_RELEVANCE]
    if len(ranked) == 0:
        print("No section is relevant enough.")
        print("===============================\n")
        return []

    texts = sections.get(ids=[metadata["section_id"] for _, metadata in ranked])
    text_by_id = dict(zip(texts["ids"], texts["documents"]))

    # Keep only sections about the crop or animal the user named
    ranked = [(score, metadata) for score, metadata in ranked
              if is_about_crops(metadata, text_by_id.get(metadata["section_id"], ""), crops)]

    # A planting-time question needs a section that gives a planting time
    if PLANTING_TIME_QUESTION.search(question):
        ranked = planting_time_sections(ranked, text_by_id)

    if len(ranked) == 0:
        print("No section is about what was asked.")
        print("===============================\n")
        return []

    # Keep sections that are almost as relevant as the best one
    cutoff = ranked[0][0] - SCORE_WINDOW
    chosen = [(score, metadata) for score, metadata in ranked if score >= cutoff][:MAX_SECTIONS]

    # Add "(continued)" sections next to the best match
    chosen_ids = {metadata["section_id"] for _, metadata in chosen}
    for neighbour in find_neighbours(chosen[0][1]):
        if neighbour["section_id"] not in chosen_ids:
            chosen.append((chosen[0][0] - 0.01, neighbour))
            chosen_ids.add(neighbour["section_id"])

    missing = [section_id for section_id in chosen_ids if section_id not in text_by_id]
    if missing:
        extra = sections.get(ids=missing)
        text_by_id.update(zip(extra["ids"], extra["documents"]))

    # Fill the space with the most relevant sections first
    context = []
    used = 0

    for score, metadata in chosen:
        text = text_by_id.get(metadata["section_id"], "").strip()
        room = MAX_ANSWER_CHARACTERS - used

        if text == "" or room < 300:
            continue
        if len(text) > room:
            text = text[:room].rsplit("\n", 1)[0] + "\n[...]"

        used = used + len(text)
        context.append({
            "document": metadata["document"],
            "section": metadata["section"],
            "subject": metadata["subject"],
            "position": metadata["position"],
            "score": score,
            "text": text
        })

    # Show sections from the same document together and in their
    # original order, so steps that run across sections stay in order
    document_rank = {}
    for item in context:
        document_rank.setdefault(item["document"], len(document_rank))
    context.sort(key=lambda item: (document_rank[item["document"]], item["position"]))

    print(f"\nShowing {len(context)} sections ({used} characters):")
    for item in context:
        print(f"  {item['score']:.3f}  {item['document']} / {item['section']}")
    print("===============================\n")

    return context


# ---------------------------------------------------------------
# Formatting the sections (used when Ollama is not running)
# ---------------------------------------------------------------

def tidy_text(text):
    # Layout fixes only; the words are not changed
    text = re.sub(r"(?m)^(\s*)(?:-\s+){2,}", r"\1- ", text)   # "- - Plowing" -> "- Plowing"
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def format_answer(context):
    blocks = []
    last_heading = None

    for item in context:
        heading = base_section_name(item["section"])
        block = tidy_text(item["text"])

        if heading and heading.lower() != last_heading:
            block = f"### {heading}\n\n{block}"
            last_heading = heading.lower()

        blocks.append(block)

    return ANSWER_OPENING + "\n\n".join(blocks)


def list_sources(context):
    sources = []
    for item in context:
        if item["document"] not in sources:
            sources.append(item["document"])
    return sources


# ---------------------------------------------------------------
# Step 4: The AI writes the answer from the sections
# ---------------------------------------------------------------

SYSTEM_PROMPT = """You are Farmora, a friendly and knowledgeable agricultural extension worker helping Filipino farmers, students and gardeners.

With each question you get FARM NOTES taken from Department of Agriculture leaflets. The FARM NOTES are the only things you know.

STRICT RULES
1. Every sentence you write must be stated in the FARM NOTES. Reword and organise them clearly, but never add a fact, number, name, reason, benefit, example or piece of advice that the FARM NOTES don't state, even if you know it is true. If you are not sure something is in the FARM NOTES, leave it out.
2. Copy numbers, rates, doses, measurements, units and names exactly as written.
3. Use only the parts of the FARM NOTES that answer the question. Skip unrelated parts. Never present notes about one crop or animal as advice for another.
4. If the question asks about something specific that the FARM NOTES don't cover, answer the rest, then name what is missing in one short sentence, e.g. "I don't have details on feeding layers." Don't add this sentence when nothing is missing.
5. If the FARM NOTES don't answer the question at all, reply with exactly this sentence and nothing else:
{MODEL_REFUSAL}
6. Some FARM NOTES were copied from leaflets and may be jumbled. Use only what is clear.
7. Never mention the FARM NOTES, notes, leaflets, documents or sources, never copy the [About ...] labels, and never write "according to". Just answer like a person who knows.

HOW TO WRITE
- Start with one or two plain sentences that answer the question directly. No heading before them.
- Then organise the rest with ### headings.
- Use numbered lists for steps, in order, with their amounts and timings.
- Use bullet points for benefits, materials, symptoms and tips. Keep each bullet to one fact from the FARM NOTES.
- Write short, clear, warm sentences in simple English. If the question is in Filipino or Taglish, answer in simple Filipino."""
SYSTEM_PROMPT = SYSTEM_PROMPT.replace("{MODEL_REFUSAL}", MODEL_REFUSAL)


def section_title(item):
    # "7.9 Wood Vinegar (Mokusaku)" -> "Wood Vinegar (Mokusaku)", plus the
    # subsection name when it adds something ("... - Fish Amino Acid (FAA)")
    title = re.sub(r"^\d+(?:\.\d+)*\s+", "", item["document"])
    section = base_section_name(item["section"])
    if section and section.lower() not in title.lower():
        title = f"{title} - {section}"
    return title


def format_notes(context):
    # Each block says which crop or animal and which topic it is about,
    # with its full heading, so other names in it ("Mokusaku") are known.
    # No section numbers the model could copy into the answer.
    blocks = []
    for item in context:
        blocks.append(f"[About {section_title(item)}]\n{tidy_text(item['text'])}")
    return "\n\n".join(blocks)


def build_messages(question, search_question, context, unknown=()):
    meaning = ""
    if search_question.strip().lower() != question.strip().lower():
        meaning = f"\n(The question means: {search_question})"

    if unknown:
        meaning = meaning + (
            "\n(The FARM NOTES have nothing about " + " or ".join(unknown) +
            ". Say in one sentence that you don't have details on " +
            " or ".join(unknown) + ", and don't mention them anywhere else.)"
        )

    user_message = f"""FARM NOTES:

{format_notes(context)}

QUESTION:
{question}{meaning}

Answer the question using only the FARM NOTES."""

    return [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=user_message)]


def format_history(history):
    lines = []
    for message in history:
        content = message["content"]
        if message["role"] == "user":
            lines.append("User: " + content)
        else:
            if len(content) > HISTORY_ANSWER_LENGTH:
                content = content[:HISTORY_ANSWER_LENGTH].rstrip() + " ..."
            lines.append("Farmora: " + content)
    return "\n".join(lines)


def rewrite_question(question, history):
    # For the search only (the answer still comes only from the documents):
    #   - "what about the second step?" -> a question that stands on its own
    #   - "Paano magtanim ng kamatis?" -> "How do I plant tomatoes?", because
    #     the documents are in English
    filipino = is_filipino(question)
    if not history and not filipino:
        return question

    conversation = "(no earlier messages)"
    if history:
        conversation = format_history(history[-HISTORY_FOR_REWRITE:])

    messages = [
        SystemMessage(content=(
            "You rewrite questions so they can be understood on their own, "
            "in English. You never answer questions."
        )),
        HumanMessage(content=f"""Conversation:
{conversation}

Latest user question:
{question}

Rewrite the latest user question as one standalone question in English.
Translate Filipino or Taglish into English. Replace words like "it", "that",
"this crop" or "the second step" with what they refer to. If it is already
a clear English question, return it unchanged. Return only the question on
one line.""")
    ]

    try:
        text = helper_llm.invoke(messages).content
    except Exception as problem:
        print("\n[Farmora] Could not rewrite the question:", problem, "\n")
        return question

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines:
        return question

    rewritten = re.sub(r"^(standalone question|rewritten question|question)\s*:\s*",
                       "", lines[0], flags=re.IGNORECASE).strip().strip('"').strip()

    # A very long "rewrite" is probably an answer, not a question
    if rewritten == "" or len(rewritten) > max(300, len(question) * 4):
        return question

    print("\n[Farmora] Standalone question:", rewritten)
    return rewritten


def is_connection_problem(problem):
    text = (type(problem).__name__ + " " + str(problem)).lower()
    return "connect" in text or "refused" in text or "ollama" in text


def write_answer(question, search_question, context):
    # Streams the AI's answer, sentence by sentence, keeping only the
    # sentences the documents support. Yields text, then a final
    # ("sources", [...]) tuple.
    all_crop_words = sorted({word for user_words, document_words in CROP_GROUPS
                             for word in user_words + document_words})
    checker = GroundingChecker(embedding_model, context, question, all_crop_words)
    stream = StreamingChecker(checker)
    shown = ""
    raw = ""

    # Crops or animals the user named that no section is about
    unknown = []
    for document_words in crops_in_question(search_question):
        if not any(is_about_crops(item, item["text"], [document_words]) for item in context):
            unknown.append(document_words[0])

    messages = build_messages(question, search_question, context, unknown)

    for chunk in answer_llm.stream(messages):
        if not chunk.content:
            continue
        raw = raw + chunk.content

        # The model refused: pass the fixed sentence on unchanged
        if raw.lstrip().startswith("I'm sorry") or raw.lstrip().startswith("I’m sorry"):
            continue

        text = stream.add(chunk.content)
        if text:
            shown = shown + text
            yield text

    if raw.lstrip().startswith(("I'm sorry", "I’m sorry")):
        yield ("refused", [])
        return

    text = stream.finish()
    if text:
        shown = shown + text
        yield text

    print("\n========== MODEL ANSWER (as written) ==========")
    print(raw.strip())
    print(f"=== {len(checker.dropped)} sentence(s) dropped by the grounding check ===\n")

    if shown.strip() == "":
        yield ("refused", [])
    else:
        yield ("sources", checker.sources())


def generate_response_stream(question, history=None):
    # This is a generator: "yield" sends each piece of the answer to
    # app.py as soon as it is checked. The last piece is SOURCES_MARKER
    # followed by the list of documents the answer came from.

    # Profanity is removed before searching, so it doesn't spoil the search
    question, has_profanity = remove_profanity(question)

    if has_profanity:
        print("\n[Farmora] Profanity found. Responding calmly.")

    canned = small_talk_answer(question)
    if canned is not None:
        yield canned
        yield SOURCES_MARKER + "[]"
        return

    # Only profanity, with no question left
    if not re.search(r"[A-Za-z]{2}", question):
        yield CALM_ANSWER if has_profanity else NO_INFO_ANSWER
        yield SOURCES_MARKER + "[]"
        return

    # An angry message is read on its own, not as a follow-up: otherwise
    # "I hate you, eat dirt" after a compost question became a compost
    # question and got a compost answer
    if has_profanity:
        search_question = rewrite_question(question, [])
    else:
        search_question = rewrite_question(question, history)
    context = find_context(search_question)

    if len(context) == 0:
        # Upset with no farming question in it: a calm reply that asks
        # what is happening on the farm
        yield CALM_ANSWER if has_profanity else NO_INFO_ANSWER
        yield SOURCES_MARKER + "[]"
        return

    if has_profanity:
        yield CALM_OPENING

    sources = []
    shown_any = False

    try:
        for piece in write_answer(question, search_question, context):
            if isinstance(piece, tuple):
                kind, sources = piece
                if kind == "refused":
                    if shown_any:
                        yield "\n\n"
                    yield NO_INFO_ANSWER
                    sources = []
            else:
                shown_any = True
                yield piece

    except Exception as problem:
        if shown_any or not is_connection_problem(problem):
            raise

        # Ollama isn't running: show the sections themselves
        print("\n[Farmora] Ollama isn't reachable; showing the sections instead.\n")
        answer = format_answer(context)
        for start in range(0, len(answer), 240):
            yield answer[start:start + 240]
        sources = list_sources(context)

    yield SOURCES_MARKER + json.dumps(sources, ensure_ascii=False)


# ---------------------------------------------------------------
# Step 4: Suggest follow-up questions
# Made from the names of other sections in the same documents, so
# every suggestion is something the documents cover.
# ---------------------------------------------------------------

def follow_up_for(metadata):
    if metadata["subject"] == "reference":
        return None    # abbreviations, units and the quick-reference table

    name = base_section_name(metadata["section"])
    name = re.sub(r"\s*\([^)]*\)", "", name).strip(" :.-")   # "Eggplant (lowland)" -> "Eggplant"

    if (name == "" or len(name) > MAX_FOLLOW_UP_NAME
            or SKIPPED_FOLLOW_UP_SECTIONS.search(name)
            or not re.search(r"[a-z]", name, re.IGNORECASE)):
        return None

    # Lower case, but keep short abbreviations such as ASF, GAP or IFS
    words = []
    for word in name.split():
        if word.isupper() and len(word.strip("()")) <= 4:
            words.append(word)
        else:
            words.append(word.lower())
    name = " ".join(words)

    subject = metadata["subject"].split(",")[0].strip() or metadata["document"]
    if subject.lower() in name.lower():
        return f"Tell me about {name}"
    return f"Tell me about {name} for {subject}"


def suggest_follow_ups(question, answer, sources=None):
    if not sources:
        return []

    shown = set(re.findall(r"(?m)^### (.+)$", answer))
    shown = {name.strip().lower() for name in shown}

    # Other sections of the same sources first, then the sections
    # nearest to them in the same part of the knowledge base
    # (after "1.3 Rice — Land Preparation": 1.4 Transplanting, 1.2 Seedbed ...)
    used = sections.get(where={"document": {"$in": list(sources)}})
    topics = list({metadata["topic"] for metadata in used["metadatas"]})
    if not topics:
        return []
    found = sections.get(where={"topic": {"$in": topics}})

    def heading_number(document):
        match = re.match(r"^(\d+(?:\.\d+)*)", document)
        return [int(part) for part in match.group(1).split(".")] if match else [999]

    first = heading_number(sources[0])

    def closeness(metadata):
        number = heading_number(metadata["document"])
        same_source = metadata["document"] in sources
        distance = abs((number[1] if len(number) > 1 else 0) - (first[1] if len(first) > 1 else 0))
        after = 0 if number >= first else 1    # prefer the next steps
        return (not same_source, number[:1] != first[:1], distance, after, metadata["position"])

    candidates = sorted(found["metadatas"], key=closeness)

    # A source's only section was the answer itself; skip it
    candidates = [metadata for metadata in candidates
                  if not (metadata["document"] in sources and metadata["position"] == 0
                          and sum(1 for other in used["metadatas"]
                                  if other["document"] == metadata["document"]) == 1)]

    suggestions = []

    for metadata in candidates:
        if base_section_name(metadata["section"]).lower() in shown:
            continue

        suggestion = follow_up_for(metadata)
        if suggestion is None or suggestion in suggestions:
            continue
        if suggestion.lower().rstrip("?") == question.lower().rstrip("?"):
            continue

        # Only suggest it if a search for it finds that section's document
        ranked = search_sections(make_search_question(suggestion))
        if ranked and ranked[0][0] >= MIN_RELEVANCE and ranked[0][1]["document"] == metadata["document"]:
            suggestions.append(suggestion)

        if len(suggestions) == 3:
            break

    return suggestions


# ---------------------------------------------------------------
# Terminal mode: run "python retrieve.py" to search without the website
# ---------------------------------------------------------------

if __name__ == "__main__":

    while True:
        question = input("\nAsk your farming question: ")

        if question.lower() in ["exit", "quit", "bye"]:
            break

        print("\nFarmora: ", end="")
        answer = ""

        for chunk in generate_response_stream(question):
            if chunk.startswith(SOURCES_MARKER):
                sources = json.loads(chunk[len(SOURCES_MARKER):])
                if sources:
                    print("\n\nSources:", "; ".join(sources))
                    for suggestion in suggest_follow_ups(question, answer, sources):
                        print("  Try:", suggestion)
                continue
            answer = answer + chunk
            print(chunk, end="", flush=True)

        print()
