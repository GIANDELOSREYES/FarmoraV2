# Farmora v3

Farmora is an agriculture and farming chatbot that answers only from farming documents, using RAG (retrieval-augmented generation), a local Llama 3 model in Ollama, and a Flask web app.

**Answers come only from the documents.** The AI writes a clear answer from the document sections it is given, and then every sentence it wrote is checked against those sections before it is shown (`grounding.py`). A sentence the documents don't support, such as a fact the AI knows from its training, is never shown; it is written to `dropped_sentences.log` instead. The documents that support the shown sentences are listed as **Sources** under the answer.

Version 3 also refuses questions about crops and animals its documents don't cover, understands Filipino and Taglish questions, and points users to the topics it can help with.

## What's new in v3

| Feature | What it does |
|---|---|
| **Grounding check** | Every sentence the AI writes is checked before it is shown: its numbers must appear in the sections, it must not name a crop or animal the sections don't mention, and its words or meaning must match a sentence in the sections. Sentences that fail are dropped and logged in `dropped_sentences.log`. |
| **Sources** | The documents that support the answer are shown under it, just above the follow-up suggestions. |
| **Structured knowledge base** | The knowledge base is `documents/farmora_knowledge_base_structured.md`, organised by part, crop and topic. Each answer's sources are its numbered headings (e.g. "1.3 Rice — Land Preparation"), so you can find exactly where the information came from. Source lists, contacts, web links and phone numbers are left out when the knowledge base is built. |
| **Works without Ollama** | If Ollama isn't running, Farmora shows the matching document sections themselves instead of an error. |
| **Crop and animal check** | If a question names a crop or animal, only sections about it are shown. If the documents have none (for example mango, sweet potato or tilapia), Farmora refuses instead of showing another crop's guide. Farm materials such as "rice hull" or "corn stover" don't count as a crop. Edit `CROP_GROUPS` in `retrieve.py` to add crops. |
| **Planting-time check** | "When should I plant…?" questions are answered only by sections that actually give a planting time or season, never by wet/dry-season fertilizer or spacing notes. |
| **Word mapping** | Words people type are matched to the words the documents use, so "pigery", "piggery" and "baboy" find the hog-raising sections, and "kamatis" finds tomato. The mapping is also in `CROP_GROUPS`. |
| **Filipino and Taglish questions** | Filipino questions are translated into English for the search, and common Filipino farming words (`FILIPINO_WORDS`, e.g. magtanim → plant, mag-alaga → raise) are added in English, so questions like "Paano magtanim ng kamatis?" find the right sections. |
| **Helpful refusals** | When the documents can't answer, Farmora asks the user to say more: "I couldn't find that in my farming guides. Can you tell me a bit more about what you'd like to know?…" (`NO_INFO_ANSWER` in `retrieve.py`), and suggests 3 questions the documents do answer. The user's reply is read together with the earlier question. |
| **Better profanity handling** | A farming question that contains profanity gets a calm opening line and then a normal answer. Any other angry message gets a calm, supportive reply. An angry message is read on its own, never as a follow-up to the previous question. |
| **Honest greeting** | The greeting lists the topics Farmora actually covers instead of promising "raising animals" in general. |
| **Test script** | `python test_questions.py` checks which questions Farmora answers or refuses, and which document each answer comes from. |

### Features from v2

| Feature | How to use it |
|---|---|
| **Chat history sidebar** | Every chat is saved in `farmora.db` and listed in the sidebar. Click a chat to open it. Chats stay after a refresh or a server restart. |
| **New chat** | Click **New chat**. The chat is saved when you send the first question and is named after that question. |
| **Rename chat** | Hover over a chat in the sidebar and click the pencil, then type the new name in the dialog. |
| **Delete a conversation** | Click the trash icon at the top right of the open chat, or next to any chat in the sidebar. A dialog asks you to confirm. The chat and all its messages are removed from `farmora.db`. |
| **Delete all chats** | Click **Delete all chats** at the bottom of the sidebar and confirm. |
| **Edit a question** | Hover over your question and click the pencil. The question becomes a text box: **Save** (or Enter) gets a new answer, **Cancel** (or Esc) keeps the old one. Answers and messages after the edited question are removed, because they replied to the old question. |
| **Stop** | While Farmora answers, the send button becomes a square Stop button. The partial answer is kept and marked "Answer stopped." |
| **Regenerate** | Click the circular arrow under the latest answer to answer the same question again. |
| **Copy** | Click the copy icon under any message. |
| **Starter questions** | The welcome screen shows 4 random farming questions. Click one to ask it. |
| **Follow-up suggestions** | After each answer, Farmora suggests up to 3 other sections of the same documents, such as "Tell me about irrigation for rice". |

## What Farmora can answer

The knowledge base is 40 Department of Agriculture and Agricultural Training Institute (DA-ATI) leaflets covering:

- **Crops:** rice, corn, strawberry, coffee, potato, and vegetables such as tomato, ampalaya, okra, pechay, squash, pole sitaw, snap bean, cabbage and hot pepper
- **Gardening:** urban and home gardening (lowland and upland), container gardening, plant propagation
- **Soil and inputs:** composting, green manuring, fertilizers, fertigation, organic concoctions, mokusaku (wood vinegar)
- **Animals:** organic hog raising, African swine fever prevention, organic poultry, goats and sheep, forage crops
- **Farm systems and safety:** integrated farming systems, food safety hazards

It doesn't cover fruit trees such as mango or banana, fish, cattle or ducks.

## Project structure

```
farmora-v3/
├── documents/
│   └── farmora_knowledge_base_structured.md   The 40 DA-ATI leaflets, organised by part, crop and topic
├── static/
│   ├── fonts/poppins.regular.ttf
│   ├── images/               Favicon (favicon.ico, favicon.png, apple-touch-icon.png)
│   └── js/script.js          Chat interface: sidebar, streaming, stop, edit, suggestions
├── templates/
│   └── index.html            Page layout: sidebar, chat area, input
├── Modelfile                 Defines the farming-guide model
├── ingest.py                 Builds vector_db/ from the documents (leaves out references and contact lines)
├── retrieve.py               RAG engine: rewrite, search, crop check, AI answer, follow-ups
├── grounding.py              Checks every sentence of the AI's answer against the documents
├── database.py               SQLite storage for chats and messages
├── app.py                    Flask server and REST API
├── test_questions.py         Answer-or-refuse tests (new)
├── requirements.txt
└── .gitignore
```

Generated while running (not included): `.venv/`, `vector_db/`, `farmora.db`, `dropped_sentences.log`.

## Setup

1. **Install Ollama** from https://ollama.com/download, then build the model from the project folder:

   ```bash
   ollama pull llama3:8b
   ollama create farming-guide -f ./Modelfile
   ```

   Without Ollama, Farmora still works but shows the document sections themselves instead of a written answer.

2. **Create a virtual environment and install the libraries:**

   ```bash
   python -m venv .venv
   .venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Build the knowledge base** (run it again whenever the documents change; it replaces the old data instead of adding duplicates):

   ```bash
   python ingest.py
   ```

   The first run downloads the multilingual embedding model (about 470 MB).

   **Coming from v2?** Delete the old `vector_db/` folder first (`rmdir /s /q vector_db` on Windows). v3 uses a different embedding model, so the old knowledge base can't be reused.

4. **Check the answer-or-refuse tests:**

   ```bash
   python test_questions.py
   ```

5. **Start Farmora:**

   ```bash
   python app.py
   ```

   Open **http://127.0.0.1:5050**. Press Ctrl + C in the terminal to stop the server.

## How v3 works

### Answering from the documents (`ingest.py`, `retrieve.py`)

1. **Sections, not blind cuts.** The knowledge base is organised as `# PART 1 — RICE PRODUCTION` → `## 1.3 Rice — Land Preparation` → `### 1.6.1 …`. Each `##` heading is a source; its own text and each of its `###` subsections become sections (longer than 3,500 characters → cut into "(continued)" parts). The Crop Quick Reference, Abbreviations, Conventions, Glossary and Filipino names are kept; the "About", "Instructions for the AI model", Table of Contents, Source Documents and Known Gaps parts are left out. (An older file whose sections start with `[Topic: … | Document: … | Section: …]` lines also works.) `ingest.py` keeps every section whole, and also cuts it into small overlapping passages (400 characters, 80 overlap). The embedding model, `paraphrase-multilingual-MiniLM-L12-v2`, reads only about the first 128 tokens of a text, so the search compares the question with these small passages, and the AI is given the *whole* section they belong to. Source lists, contacts, web links and phone numbers are left out when the knowledge base is built.
2. **Question rewriting and word mapping.** A follow-up such as "what about the second step?" is rewritten into a question that stands on its own, and a Filipino question is translated into English; this is used only for the search. Then words from `CROP_GROUPS` that the documents don't use are mapped to ones they do ("what is pigery" is searched as "what is pigery hog"), and Filipino farming words from `FILIPINO_WORDS` get their English words added.
3. **Relevance filtering.** Each section is scored by its best passage (cosine similarity, 0–1). Sections below `MIN_RELEVANCE` are dropped; if none are left, Farmora refuses. The embedding model scores rare technical words poorly, so a section whose heading shares a rare word with the question ("What is fertigation?" → "7.10 Fertigation") is raised to `HEADING_MATCH_SCORE`, if its meaning score is at least `MIN_HEADING_MATCH_RELEVANCE`. Abbreviations and Filipino names from the knowledge base's own tables are added to the search ("FPJ" → "Fermented Plant Juice", "kamote" → "sweet potato"), plus `EXTRA_TERM_ALIASES` ("mokusaku" → "wood vinegar").
4. **Crop and animal check.** If the question names crops or animals, only sections whose document, subject or section name names them (or whose text mentions them at least twice) are kept. If none are left, Farmora refuses.
5. **Planting-time check.** For "when should I plant…?" questions, only sections that state a planting time or season are kept. Because a planting time is often one sentence inside a section about something else, every section of the matching documents is checked, not just the ones the search found.
6. **The AI writes the answer.** Farmora gives the AI the sections within `SCORE_WINDOW` (0.08) of the best one, up to 4 sections and 7,000 characters, plus a section's "(continued)" neighbour. The prompt tells it to use only these sections, reword without adding anything, and organise the answer with headings, numbered steps and bullets. If the user named a crop or animal the sections don't cover, it is told to say so in one sentence.
7. **The grounding check (`grounding.py`).** The answer is checked one line at a time as it streams, so it still appears quickly. A sentence is shown only if:
   - every number in it appears in the sections ("0.90" and ".9" count as the same number),
   - it doesn't name a crop or animal the sections never mention, and
   - nearly all its farming words appear together in one sentence of the sections, or its meaning is close to one (compared with the search's embedding model).

   Headings are only shown if something under them passes. Dropped sentences are printed in the terminal and written to `dropped_sentences.log`. If nothing passes, Farmora refuses.
8. **Sources.** The documents of the sentences that passed are sent as the answer's sources.
9. **Refusals.** Instead of a bare refusal, Farmora asks the user to say more about what they want to know, and suggests 3 questions the documents answer. Because follow-up questions are rewritten using the conversation, a reply like "it's for my tomatoes" is searched together with the earlier question.
10. **Follow-ups.** Suggestions are other sections of the same documents, and each one is only shown if searching for it finds that document again.
11. **Without Ollama.** If Ollama can't be reached, the matching sections are shown as they are, under their section headings.

### Profanity

Profanity is removed before searching, using the English and Filipino list in `PROFANE_WORDS` (`retrieve.py`).

| Message | Reply |
|---|---|
| Profanity with a farming question the documents cover | Calm opening line, then the answer |
| Any other message with profanity ("i hate you, eat dirt") | Calm, supportive reply asking what's happening on the farm |

### Testing (`test_questions.py`)

The script runs each question through the same search and checks the app uses, and prints PASS or FAIL with the documents the answer came from. A test can also name the document an answer must come from.

```
PASS  expected answer  got answer  How do I prepare the land for hybrid rice?
      sources: Planting Guide for Hybrid Rice
PASS  expected refuse  got refuse  How do I grow sweet potato?
```

- **Add a test for every bad answer** you find in the app, as a new line in `TESTS`.
- **Run the tests after any change** to `MIN_RELEVANCE`, `CROP_GROUPS`, the embedding model or the documents.
- **To tune `MIN_RELEVANCE`,** set it roughly halfway between the lowest score of an "answer" question and the highest score of a "refuse" question (the scores are printed in the terminal under RETRIEVAL).

### Database (`database.py`)

SQLite comes with Python, so no extra package is needed. The database file `farmora.db` is created automatically on first run.

| Table | Columns |
|---|---|
| `chats` | `id`, `title`, `created_at`, `updated_at` |
| `messages` | `id`, `chat_id`, `role` (`user` / `assistant`), `content`, `stopped`, `sources` (JSON list), `created_at` |

Deleting a chat also deletes its messages (`ON DELETE CASCADE`). An older `farmora.db` gets the `sources` column automatically. To start over with no history, stop the server and delete `farmora.db`.

### REST API (`app.py`)

| Method | Route | Action |
|---|---|---|
| `GET` | `/api/chats` | List all chats (Read) |
| `POST` | `/api/chats` | Create a chat (Create) |
| `GET` | `/api/chats/<id>` | Get a chat with its messages (Read) |
| `PATCH` | `/api/chats/<id>` | Rename a chat (Update) |
| `DELETE` | `/api/chats/<id>` | Delete a chat (Delete) |
| `DELETE` | `/api/chats` | Delete all chats |
| `POST` | `/api/chats/<id>/messages` | Send a question; streams the answer as text |
| `POST` | `/api/chats/<id>/regenerate` | Answer the last question again; streams the answer |
| `PATCH` | `/api/chats/<id>/messages/<message_id>` | Edit a question and remove everything after it (Update) |
| `GET` | `/api/suggestions` | Get 4 starter questions |
| `POST` | `/api/chats/<id>/follow-ups` | Get follow-up questions for the last answer |

### Stop button

The browser cancels the request with an `AbortController`. Flask notices the closed connection and stops the answer generator. The partial answer is saved with `stopped = 1`.

### Settings you can change

| Setting | File | Default |
|---|---|---|
| `MIN_RELEVANCE` | `retrieve.py` | `0.48`. Below this the documents can't answer. Tune it with `test_questions.py` after changing the embedding model or documents |
| `MODEL_NAME` | `retrieve.py` | `"farming-guide"` |
| `SCORE_WINDOW` / `MAX_SECTIONS` | `retrieve.py` | `0.08` / `4` sections per answer |
| `MAX_ANSWER_CHARACTERS` | `retrieve.py` | `7000` characters of document text given to the AI |
| `MIN_SIMILARITY` / `MIN_WORD_COVERAGE` | `grounding.py` | How closely a sentence must match the documents to be shown. Raise them to be stricter; check `dropped_sentences.log` after changing |
| `CROP_GROUPS` | `retrieve.py` | Crops and animals for the crop check and word mapping |
| `FILIPINO_WORDS` | `retrieve.py` | Filipino farming words and their English search words |
| `NO_INFO_ANSWER` | `retrieve.py` | What Farmora says when the documents can't answer |
| `PROFANE_WORDS` | `retrieve.py` | English and Filipino profanity list |
| `STARTER_QUESTIONS` | `retrieve.py` | 10 farming questions |
| `EMBEDDING_MODEL` | `ingest.py` | `paraphrase-multilingual-MiniLM-L12-v2` (run `ingest.py` after changing) |
| `PASSAGE_SIZE` / `PASSAGE_OVERLAP` | `ingest.py` | `400` / `80` characters (run `ingest.py` after changing) |
| `port` | `app.py` (last line) | `5050` |
| `TITLE_LENGTH` | `app.py` | Chat titles cut at `40` characters |

## Notes

- **The crop check only knows listed crops.** A crop or animal missing from `CROP_GROUPS` falls back to the relevance check alone. Add a row when you find one.
- **The grounding check is strict.** It can drop a correct sentence the AI worded very differently from the documents, so an answer may occasionally miss a detail. Check `dropped_sentences.log` to see what was dropped and why.
- **To change the knowledge**, edit `documents/farmora_knowledge_base_structured.md` (keep the `#`/`##`/`###` heading layout) and run `ingest.py` again. New terms in its ABBREVIATIONS or "Filipino / Local Names" tables are used by the search automatically.
- **Follow-up suggestions** are skipped after errors and stopped answers. After a refusal, 3 starter questions are suggested instead.
- **All chats are shared** by everyone who opens the app on this server. It's designed for running locally on one computer.
- **Internet is needed** while using the page, because Tailwind CSS, marked and DOMPurify load from a CDN (marked and DOMPurify are pinned to tested versions).
- **Before deploying,** set `debug=False` in `app.run()`.