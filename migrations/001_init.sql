-- 001: the Phase 1 knowledge store schema.
-- All timestamps are timestamptz (stored in UTC). IDs are integers so an LLM can quote them back.

-- pg_trgm is a trusted extension, so the database owner can create it; db/setup.sql
-- also creates it. IF NOT EXISTS makes this a no-op when it's already there.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- A concept in one subject. verified and has_quiz are computed when read.
-- score and best_score stay NULL until the concept has quiz questions.
CREATE TABLE concepts (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject     text NOT NULL,
    title       text NOT NULL,
    category    text NOT NULL,
    score       numeric(3, 2) CHECK (score BETWEEN 0 AND 1),
    best_score  numeric(3, 2) CHECK (best_score BETWEEN 0 AND 1),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX concepts_subject_category_idx ON concepts (subject, category, updated_at DESC);

-- One row for the title and one per alias. The unique index is what makes
-- titles and aliases unique within a subject.
CREATE TABLE concept_names (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id  bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    subject     text NOT NULL,
    name        text NOT NULL CHECK (btrim(name) <> ''),
    name_norm   text NOT NULL CHECK (name_norm <> ''),
    is_title    boolean NOT NULL DEFAULT false,
    CONSTRAINT concept_names_subject_name_norm_key UNIQUE (subject, name_norm)
);
CREATE INDEX concept_names_concept_idx ON concept_names (concept_id);
CREATE UNIQUE INDEX concept_names_one_title_idx ON concept_names (concept_id) WHERE is_title;
CREATE INDEX concept_names_trgm_idx ON concept_names USING gin (name_norm gin_trgm_ops);

-- Acronyms derived from multi-word titles and aliases. Used for near matches only.
CREATE TABLE concept_initials (
    concept_id  bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    initials    text NOT NULL CHECK (initials <> ''),
    PRIMARY KEY (concept_id, initials)
);
CREATE INDEX concept_initials_initials_idx ON concept_initials (initials);

-- The learner's notes, oldest first by id. Never edited in Phase 1.
CREATE TABLE notes (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id  bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    author      text NOT NULL CHECK (author IN ('learner', 'claude')),
    text        text NOT NULL CHECK (btrim(text) <> ''),
    verified    boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    search_doc  tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX notes_concept_idx ON notes (concept_id, id);
CREATE INDEX notes_search_idx ON notes USING gin (search_doc);

-- Every note needs at least one source; the server checks that before inserting.
CREATE TABLE note_sources (
    note_id   bigint NOT NULL REFERENCES notes (id) ON DELETE CASCADE,
    position  smallint NOT NULL CHECK (position >= 0),
    text      text NOT NULL CHECK (btrim(text) <> ''),
    PRIMARY KEY (note_id, position)
);

-- One row per linked pair, smaller id first, so a link works in both directions.
CREATE TABLE concept_links (
    a_id  bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    b_id  bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    PRIMARY KEY (a_id, b_id),
    CHECK (a_id < b_id)
);
CREATE INDEX concept_links_b_idx ON concept_links (b_id);

-- Quiz questions on a Leitner schedule. note_id is the note the question came with, or NULL.
CREATE TABLE quiz_questions (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id      bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    note_id         bigint REFERENCES notes (id) ON DELETE SET NULL,
    position        integer NOT NULL CHECK (position >= 0),
    question        text NOT NULL CHECK (btrim(question) <> ''),
    answer          text NOT NULL CHECK (btrim(answer) <> ''),
    choices         jsonb CHECK (choices IS NULL OR jsonb_typeof(choices) = 'array'),
    box             smallint NOT NULL DEFAULT 1 CHECK (box BETWEEN 1 AND 5),
    next_review_at  timestamptz NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX quiz_questions_concept_idx ON quiz_questions (concept_id, position);
CREATE INDEX quiz_questions_note_idx ON quiz_questions (note_id);
CREATE INDEX quiz_questions_due_idx ON quiz_questions (next_review_at);

CREATE TABLE quiz_attempts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_id     bigint NOT NULL REFERENCES quiz_questions (id) ON DELETE CASCADE,
    correct         boolean NOT NULL,
    learner_answer  text,
    attempted_at    timestamptz NOT NULL
);
CREATE INDEX quiz_attempts_question_idx ON quiz_attempts (question_id, attempted_at);

-- Free recall attempts: history only, never part of the schedule or the score.
CREATE TABLE recalls (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id   bigint NOT NULL REFERENCES concepts (id) ON DELETE CASCADE,
    grade        text NOT NULL CHECK (grade IN ('missed', 'partial', 'solid')),
    gaps         jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(gaps) = 'array'),
    recall_text  text,
    recalled_at  timestamptz NOT NULL
);
CREATE INDEX recalls_concept_idx ON recalls (concept_id, recalled_at);
