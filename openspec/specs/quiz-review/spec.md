# quiz-review Specification

## Purpose

Helps the learner remember concepts over time. Quiz questions follow a Leitner schedule: Claude fetches due questions, grades the answers itself and records each result, which moves the question between boxes and updates mastery. Free recall attempts are logged as history alongside the quiz.

## Requirements

### Requirement: Get quiz for one concept
`get_quiz` with a concept id SHALL return that concept's id, title and `has_quiz`, and all its questions. Each question includes its id, `note_id`, question, choices (or null), answer, box, `next_review_at` and `due`. A concept with no questions returns an empty list. An unknown id MUST give `concept_not_found`.

#### Scenario: Known concept
- **WHEN** `get_quiz` is called with the id of a concept that has two questions
- **THEN** the result has `mode` "concept" and one entry in `concepts` holding both questions, each with its answer and `note_id`

#### Scenario: Concept without questions
- **WHEN** `get_quiz` is called with the id of a concept that has no questions
- **THEN** the result lists that concept with `has_quiz` false and no questions, and isn't an error

#### Scenario: Unknown concept
- **WHEN** `get_quiz` is called with an id that no concept has
- **THEN** the tool returns an error with code `concept_not_found`

### Requirement: Get due quiz in batches
`get_quiz("due", limit)` SHALL return, grouped by concept, up to `limit` questions (1–20, default 10) whose `next_review_at` is at or before now, the earliest due first. It SHALL include `remaining_due`, the number of due questions left out. When nothing is due, it SHALL return no concepts and `next_due_at`, the earliest upcoming review (or null).

#### Scenario: More due than the limit
- **WHEN** 14 questions are due and `get_quiz("due")` is called without a limit
- **THEN** it returns the 10 earliest due and `remaining_due` is 4

#### Scenario: Nothing due
- **WHEN** no question is due and the earliest next review is tomorrow
- **THEN** `concepts` is empty, `remaining_due` is 0 and `next_due_at` is tomorrow's review time

#### Scenario: Invalid target or limit
- **WHEN** `get_quiz` is called with "soon", or with a limit of 50
- **THEN** the tool returns an error with code `invalid_input` that names `target` or `limit`

### Requirement: New questions are due at once
A new question, whether from `save_concept` or `add_note`, SHALL start in Leitner box 1 with `next_review_at` set to the time it was stored.

#### Scenario: Just saved
- **WHEN** a concept is saved with two questions and `get_quiz("due")` is called straight away
- **THEN** both questions are listed

### Requirement: Record a quiz attempt
`submit_quiz_result(question_id, correct, learner_answer?)` SHALL record an attempt with its time, result and optional learner answer (up to 1,000 characters). It SHALL return status `recorded`, the question's new box and `next_review_at`, and the concept's `score`, `best_score` and progress. An unknown id MUST give `question_not_found` and record nothing.

#### Scenario: Attempt recorded
- **WHEN** `submit_quiz_result` is called with a valid question id, `correct` true and a learner answer
- **THEN** the result has status `recorded`, the attempt stores that answer, and `progress.quiz_attempts` has gone up by 1

#### Scenario: Unknown question
- **WHEN** `submit_quiz_result` is called with an id that no question has
- **THEN** the tool returns an error with code `question_not_found`

### Requirement: Point back to the note after a wrong answer
When `correct` is false and the question is tied to a note, the result SHALL include `review_note` with that note's id, text and sources, so Claude can tell the learner what to reread. For a question with `note_id` null, `review_note` SHALL be null.

#### Scenario: Wrong answer on a tied question
- **WHEN** a question tied to note 7 is answered wrongly
- **THEN** the result's `review_note` holds note 7's text and sources

### Requirement: Leitner scheduling
Boxes 1–5 SHALL have intervals of 1, 3, 7, 14 and 30 days, where a day is 24 hours and times are stored in UTC. A correct answer moves the question up one box (staying at 5). A wrong answer moves it to box 1. `next_review_at` becomes the attempt time plus the new box's interval.

#### Scenario: Correct answer
- **WHEN** a question in box 2 is answered correctly
- **THEN** it moves to box 3 and is next due 7 days after the attempt

#### Scenario: Correct answer at top box
- **WHEN** a question in box 5 is answered correctly
- **THEN** it stays in box 5 and is next due 30 days after the attempt

#### Scenario: Wrong answer
- **WHEN** a question in box 4 is answered wrongly
- **THEN** it moves to box 1 and is next due 1 day after the attempt

### Requirement: Box-based mastery score
A concept's `score` SHALL be the average of (box − 1) / 4 over its questions, from 0 to 1, rounded to two decimals. `best_score` SHALL be the highest `score` the concept has had. Both SHALL be null for a concept with no questions. Recall grades never affect them.

#### Scenario: Score from boxes
- **WHEN** a concept has two questions, in box 5 and box 3
- **THEN** its `score` is 0.75

#### Scenario: New questions score zero
- **WHEN** a concept has just been saved with questions
- **THEN** its `score` is 0

#### Scenario: Best score kept
- **WHEN** a concept's score drops from 1.0 to 0.5 after a wrong answer
- **THEN** its `best_score` stays at 1.0

#### Scenario: Questions added later
- **WHEN** `add_note` adds the first questions to a concept that had none
- **THEN** its `score` and `best_score` change from null to 0

### Requirement: Record a recall
`record_recall(concept_id, grade, gaps, recall_text?)` SHALL log a recall attempt: `grade` is `missed`, `partial` or `solid`; `gaps` is up to 10 items of 1–300 characters each (it may be empty); `recall_text` is up to 8,000 characters. It SHALL return status `recorded` and the updated progress. An unknown id MUST give `concept_not_found`.

#### Scenario: Recall logged
- **WHEN** `record_recall` is called with grade `partial` and gaps ["didn't mention reranking"]
- **THEN** progress shows `recall_count` up by 1, `last_recall_grade` `partial` and `last_recalled_at` set to now

#### Scenario: Invalid grade
- **WHEN** `record_recall` is called with grade `great`
- **THEN** the tool returns an error with code `invalid_input` that names `grade`

### Requirement: Recall doesn't change the schedule
Logging a recall MUST NOT change any question's box or `next_review_at`, nor the concept's `score` or `best_score`.

#### Scenario: Solid recall on a due concept
- **WHEN** a concept is due and `record_recall` is called with grade `solid`
- **THEN** the concept is still due and its score is unchanged
