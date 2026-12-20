# knowledge-search Specification

## Purpose

Lets the learner's Claude look up what the learner has already saved, after the learner has tried to recall a topic. It returns the learner's own notes to summarize from, and tells Claude what to do next: compare with the recall, confirm a near match, or save something new if it fits the study area.

## Requirements

### Requirement: Query normalization
`search_knowledge` SHALL compare queries with titles and aliases ignoring case, surrounding whitespace and repeated inner whitespace. A blank query MUST be rejected with error code `invalid_input`.

#### Scenario: Case and spacing ignored
- **WHEN** "Embeddings" is stored and the query is "  EMBEDDINGS "
- **THEN** the status is `found`

#### Scenario: Blank query
- **WHEN** the query is `"   "`
- **THEN** the tool returns an error with code `invalid_input` that names `query`

### Requirement: Search within the active subject
Search SHALL look only at concepts in the active subject. Every successful result SHALL include `subject` with its id, name, description and categories, so Claude can judge whether a topic fits.

#### Scenario: Subject in results
- **WHEN** any search succeeds
- **THEN** the result's `subject.id` is `ai-engineering` and `subject.categories` lists the nine categories

### Requirement: Found status
When the query exactly matches one concept's title or alias, the status SHALL be `found` and the result SHALL include that concept, its learner progress and its related concepts. Derived initials never produce `found`.

#### Scenario: Match by title
- **WHEN** "Retrieval-Augmented Generation" is stored and the query is "retrieval-augmented generation"
- **THEN** the status is `found` and `concept.title` is "Retrieval-Augmented Generation"

#### Scenario: Match by alias
- **WHEN** that concept has alias "RAG" and the query is "rag"
- **THEN** the status is `found`

### Requirement: Close and several statuses
With no exact match, search SHALL find candidates by approximate title or alias, by derived initials, and by full text over the title and all note text. One candidate gives `close`, with its full concept, progress and related concepts. Two or more give `several`: up to 5 candidates, best first, and no full concept.

#### Scenario: Typo
- **WHEN** only "Embeddings" is stored and the query is "embedings"
- **THEN** the status is `close`, `concept.title` is "Embeddings" and `candidates` lists that one concept

#### Scenario: Acronym without an alias
- **WHEN** "Retrieval-Augmented Generation" is stored without alias "RAG" and the query is "RAG"
- **THEN** the status is `close` and the candidate is "Retrieval-Augmented Generation"

#### Scenario: Several matches
- **WHEN** "Vector database" and "Vector search" are stored and the query is "vector"
- **THEN** the status is `several`, `concept` is null and `candidates` lists both, each with id, title and category

#### Scenario: Full-text match in a note
- **WHEN** a concept titled "Reranking" has a note mentioning "cross-encoder" and the query is "cross-encoder"
- **THEN** "Reranking" is among the candidates

### Requirement: Not found status
With no exact match and no candidate, the status SHALL be `not_found`, with `concept` null and `candidates` and `related` empty.

#### Scenario: Unknown topic
- **WHEN** nothing like "how do volcanoes work" is stored and that is the query
- **THEN** the status is `not_found`

### Requirement: Concept fields in results
A returned concept SHALL include id, subject, title, category, aliases, `notes` (all of them, oldest first, each with id, text, author, sources, verified and created_at), `sources` (all notes' sources combined, no duplicates), `score`, `has_quiz`, `verified`, `created_at` and `updated_at`.

#### Scenario: Notes returned in full
- **WHEN** a found concept has three notes
- **THEN** `concept.notes` holds all three in full, the oldest first

#### Scenario: Combined sources
- **WHEN** two notes both cite "Lewis et al. 2020" and one also cites a blog post
- **THEN** `concept.sources` lists "Lewis et al. 2020" once and the blog post once

### Requirement: Learner progress in results
With a concept, the result SHALL include `progress`: `quiz_attempts`, `best_score`, `due_for_review` (true when any question is due), `next_review_at`, `last_attempt_at`, `recall_count`, `last_recalled_at` and `last_recall_grade`. Fields with no data yet are 0 for counts and null otherwise. A concept with no quiz is never due.

#### Scenario: Saved with questions, never quizzed
- **WHEN** a concept was just saved with two quiz questions and is found by search
- **THEN** `progress` shows 0 attempts, `best_score` 0, `due_for_review` true and `last_attempt_at` null

#### Scenario: Saved without questions
- **WHEN** a concept with no quiz questions is found
- **THEN** `concept.has_quiz` is false, `concept.score` and `progress.best_score` are null, and `due_for_review` is false

### Requirement: Related concepts
With a concept, `related` SHALL list up to 5 other concepts, each with id, title and `link`. Explicit links (`link` `explicit`) come first, then other concepts in the same category (`link` `category`), most recently updated first, until there are 5.

#### Scenario: Explicit link across categories
- **WHEN** "Retrieval-Augmented Generation" (`rag`) is linked to "Embeddings" (`embeddings`) and is found
- **THEN** `related` starts with "Embeddings" marked `explicit`

#### Scenario: Category fill
- **WHEN** a found concept has no explicit links and "Reranking" shares its category
- **THEN** `related` includes "Reranking" marked `category`, and never the concept itself

### Requirement: Next step guidance
Every successful result SHALL include `next_step` with an `action` and plain-language `instructions`. `found` gives `recall_first`; `close` and `several` give `show`; `not_found` gives `save_new`. The instructions SHALL tell Claude to summarize only from the returned notes, not from its own knowledge.

#### Scenario: Existing concept gets recall_first
- **WHEN** a saved concept is searched by its title
- **THEN** the status is `found` and `next_step.action` is `recall_first`

#### Scenario: Near match gets show
- **WHEN** the status is `close` or `several`
- **THEN** `next_step.action` is `show`

#### Scenario: Unknown topic gets save_new
- **WHEN** the status is `not_found`
- **THEN** `next_step.action` is `save_new`

### Requirement: recall_first instructions
The `recall_first` instructions SHALL tell Claude to: ask the learner to recall the concept if they haven't yet; summarize the saved notes; compare that with the recall and point out gaps and mistakes; then call `record_recall` with a grade and the gaps.

#### Scenario: Recall loop described
- **WHEN** the action is `recall_first`
- **THEN** the instructions mention recalling first, summarizing from the notes, and calling `record_recall`

### Requirement: show instructions
The `show` instructions SHALL tell Claude to show the candidates and have the learner confirm which one they meant, never treating a near match as found without that confirmation. For `close`, they SHALL also tell Claude to offer to save the learner's wording as an alias with `add_note`.

#### Scenario: Alias offer on close
- **WHEN** the status is `close`
- **THEN** the instructions say to confirm with the learner and offer to add the query as an alias via `add_note`

### Requirement: save_new instructions
The `save_new` instructions SHALL tell Claude to check the topic against the subject first: if it doesn't fit, say it is out of scope and save nothing. If it fits, ask whether to save the learner's recall as it stands or to fill gaps with sourced material first. Then show a learner version and a Claude version for the learner to pick, and save with at least one source.

#### Scenario: Scope check comes first
- **WHEN** the action is `save_new`
- **THEN** the instructions start with the scope check against `subject`, and say at least one source is required to save

#### Scenario: Both versions offered
- **WHEN** the action is `save_new`
- **THEN** the instructions say to offer the learner's version and a Claude version, include acronym and expanded-form aliases, and offer quiz questions
