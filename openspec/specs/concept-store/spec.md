# concept-store Specification

## Purpose

Keeps the learner's personal library of concepts within one study subject. Each concept holds a growing list of sourced notes, written by the learner or by Claude, plus aliases, links to related concepts and quiz questions. The library is the source of truth that Claude summarizes from.

## Requirements

### Requirement: Subject configuration
The system SHALL load its subjects from a config file in the repo. Each subject has an id, a name, a description and a list of category ids. Phase 1 SHALL ship one subject, `ai-engineering`, with the categories `llm-fundamentals`, `prompting`, `rag`, `embeddings`, `agents`, `evals`, `safety`, `mlops` and `data`, and use it as the active subject for every tool.

#### Scenario: Shipped config
- **WHEN** the server starts with the shipped config
- **THEN** the active subject is `ai-engineering` with exactly those nine categories

#### Scenario: Category added in config
- **WHEN** `interpretability` is added to the subject's categories in the config file and the server restarts
- **THEN** `save_concept` accepts category `interpretability` with no database migration

### Requirement: Save a new concept
`save_concept` SHALL create a concept in the active subject from a title, a category, one required first note (`text`, `author`, `sources`, optional `verified`), and optional `aliases`, `related`, `quiz_questions` and `confirm_new`. It SHALL return status `saved` and the concept in the same shape `search_knowledge` uses.

#### Scenario: Valid save
- **WHEN** `save_concept` is called with title "Retrieval-Augmented Generation", category `rag`, alias "RAG", and a note by `learner` with one source
- **THEN** the result has status `saved`, a new concept id, one note authored by `learner`, and the alias "RAG"

### Requirement: Note authorship
Every note SHALL record its `author`, either `learner` (the learner's own words) or `claude` (a version Claude wrote and the learner chose). Any other value MUST be rejected with `invalid_input`.

#### Scenario: Claude-written note
- **WHEN** a note is saved with `author` set to `claude`
- **THEN** the stored note returns `author` `claude`

#### Scenario: Unknown author
- **WHEN** a note is saved with `author` set to `teacher`
- **THEN** the tool returns an error with code `invalid_input` that names `author`

### Requirement: Every note needs a source
A note MUST have at least one source that isn't blank after trimming whitespace. A note without one SHALL be rejected with code `missing_sources`, on `save_concept` and on `add_note` alike. Nothing is stored when a call is rejected.

#### Scenario: First note without sources
- **WHEN** `save_concept` is called with a note whose `sources` is `[]`
- **THEN** the tool returns an error with code `missing_sources` and nothing is stored

#### Scenario: Added note with only blank sources
- **WHEN** `add_note` is called with text and `sources` set to `["  "]`
- **THEN** the tool returns an error with code `missing_sources`

### Requirement: Category must belong to the subject
`save_concept` MUST reject a category that isn't in the active subject's category list, with code `out_of_scope`. The error SHALL list the allowed categories.

#### Scenario: Category outside the subject
- **WHEN** `save_concept` is called with category `biology`
- **THEN** the tool returns an error with code `out_of_scope` listing the nine allowed categories

### Requirement: Required fields are validated
`save_concept` MUST reject a blank title or category, a missing first note, or blank note text. Each quiz question needs a non-blank question and answer. Each rejection SHALL use `invalid_input` and name the field at fault.

#### Scenario: Blank title
- **WHEN** `save_concept` is called with title `""`
- **THEN** the tool returns an error with code `invalid_input` that names `title`

#### Scenario: Blank note text
- **WHEN** `save_concept` is called with a note whose text is `"  "`
- **THEN** the tool returns an error with code `invalid_input` that names `note.text`

### Requirement: Size limits
Each call SHALL stay within these limits: title and each alias 1–120 characters; up to 10 aliases, 10 related links and 20 quiz questions; note text up to 8,000 characters; 1–10 sources per note, each up to 500 characters; question and answer up to 1,000 characters each; 2–6 choices, each up to 200 characters. Over a limit is `invalid_input`, naming the field and limit. Nothing is truncated.

#### Scenario: Note too long
- **WHEN** `add_note` is called with 8,001 characters of text
- **THEN** the tool returns an error with code `invalid_input` that names `text` and the 8,000-character limit, and nothing is stored

### Requirement: Titles and aliases are unique within a subject
A title or alias MUST NOT equal, after normalizing case and whitespace, any title or alias of another concept in the same subject. A clash SHALL be rejected with code `duplicate_concept`, carrying the existing concept's id and title and telling the caller to use `add_note`.

#### Scenario: Duplicate title
- **WHEN** "Retrieval-Augmented Generation" is stored and `save_concept` is called with title "retrieval-augmented generation "
- **THEN** the tool returns an error with code `duplicate_concept` carrying the existing id and title and a hint to use `add_note`

#### Scenario: Alias clashes with an existing alias
- **WHEN** a concept has alias "RAG" and `add_note` adds alias "rag" to a different concept
- **THEN** the tool returns an error with code `duplicate_concept`

### Requirement: Derived acronyms
For every title or alias of two or more words, the system SHALL derive its initials twice: once counting every word, once skipping small words (a, an, and, for, in, of, on, or, the, to, with). Hyphens and spaces both separate words. Derived initials are used only for near matching, never for exact matches.

#### Scenario: Acronym derived
- **WHEN** a concept is titled "Retrieval-Augmented Generation"
- **THEN** its derived initials include `rag`

#### Scenario: Small words skipped
- **WHEN** a concept is titled "Mixture of Experts"
- **THEN** its derived initials include both `moe` and `me`

### Requirement: Near-duplicate guard
Before creating a concept, `save_concept` SHALL run the same near-match search as `search_knowledge` (approximate names, derived initials, full text) on the new title and aliases. If it finds candidates and `confirm_new` isn't true, it MUST store nothing and return code `possible_duplicate` with up to 5 candidates (id, title, category).

#### Scenario: Acronym of an existing concept
- **WHEN** "Retrieval-Augmented Generation" is stored without alias "RAG" and `save_concept` is called with title "RAG"
- **THEN** the tool returns an error with code `possible_duplicate` listing "Retrieval-Augmented Generation"

#### Scenario: Confirmed as new
- **WHEN** the same call is repeated with `confirm_new` set to true
- **THEN** the concept is saved

### Requirement: Add to an existing concept
`add_note(concept_id, ...)` SHALL add any of: one note (`text`, `author`, `sources`, optional `verified`), `aliases`, `related` and `quiz_questions`. At least one of `text`, `aliases`, `related` or `quiz_questions` MUST be given. `author` and `sources` are required only when there is text. It SHALL return status `updated` and the concept.

#### Scenario: Alias only
- **WHEN** `add_note` is called with only `aliases` ["retrieval augmented gen"]
- **THEN** the alias is stored, no note is added, and the result has status `updated`

#### Scenario: Nothing to add
- **WHEN** `add_note` is called with only a concept id
- **THEN** the tool returns an error with code `invalid_input`

#### Scenario: Unknown concept
- **WHEN** `add_note` is called with an id that no concept has
- **THEN** the tool returns an error with code `concept_not_found`

### Requirement: Notes are kept in order
A concept's notes SHALL keep the order they were added in, each with its own id, `created_at`, author, sources and verified flag. Notes are never changed or removed in Phase 1.

#### Scenario: Second note appended
- **WHEN** a concept has one note and `add_note` adds another
- **THEN** the concept returns two notes, the earlier one first

### Requirement: Related links
`save_concept` and `add_note` SHALL accept `related`, a list of existing concept ids or titles in the same subject. A link SHALL work in both directions. A link to the concept itself or to an unknown concept MUST be rejected with `invalid_input`, naming the entry. A link that already exists is ignored.

#### Scenario: Link works both ways
- **WHEN** "Embeddings" exists and "Retrieval-Augmented Generation" is saved with `related` ["Embeddings"]
- **THEN** each concept lists the other as an explicit related concept

#### Scenario: Unknown related title
- **WHEN** `related` contains "Vector magic" and no such concept exists
- **THEN** the tool returns an error with code `invalid_input` that names "Vector magic"

### Requirement: Quiz questions are optional and tied to notes
Quiz questions are optional on both tools. Each question SHALL have a question and an answer, plus optional `choices` that MUST include the answer. Questions sent with note text SHALL be tied to that note. Questions sent without note text SHALL have `note_id` null.

#### Scenario: Save without questions
- **WHEN** `save_concept` is called with no `quiz_questions`
- **THEN** the concept is saved and reports `has_quiz` false

#### Scenario: Questions tied to the new note
- **WHEN** `add_note` is called with text and two quiz questions
- **THEN** both questions carry the id of the note that call created

#### Scenario: Answer missing from choices
- **WHEN** a question has choices ["cosine", "dot product"] and answer "euclidean"
- **THEN** the tool returns an error with code `invalid_input` that names the question

### Requirement: Verification per note
Each note SHALL have a `verified` flag, optional on input and false by default, meaning its sources were checked against its text. A concept's `verified` SHALL be true only when all its notes are verified.

#### Scenario: One unverified note
- **WHEN** a concept has a verified first note and an unverified second note
- **THEN** the concept's `verified` is false, and each note shows its own flag

### Requirement: Writes are atomic
Each `save_concept` or `add_note` call SHALL store everything it was given, or nothing at all.

#### Scenario: Failure mid-call
- **WHEN** storing one quiz question in an `add_note` call fails
- **THEN** none of that call's note, aliases, links or questions is stored
