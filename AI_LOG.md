# AI log

Codex helped read the brief, implement the Python CLI and web app, write the regression tests, and prepare the documentation. These are changes and checks made during the AI-assisted build.

| Issue or change | How it was noticed and addressed |
| --- | --- |
| The original data inspection tried to parse every JSONL row at once and stopped on the invalid row. | The inspection raised a JSON decoding error. The CLI now catches bad rows individually, and a test puts a malformed row between two usable records. |
| A draft could present a plausible sentence as evidence even when the applicant never wrote it. | The test endpoint returned one real quote and one invented quote. The client now checks each quote against the named source field and the test expects only the real quote. |
| A failed model endpoint could produce an output directory full of fallback drafts and look like a model run had succeeded. | Reviewing the fallback path showed it wrote the same filenames. The CLI now records fallback provenance, prints a fallback count and exits with an error when every draft fell back. |
| A form offering Decline could save an empty reason if the browser form was bypassed. | The integration test posts directly to the server. The server now rejects a missing decline reason and the test confirms only valid decisions reach the CSV. |
| The first local prompt produced a single string for staff questions and invented both quotes. | Inspecting the raw response for an Arduino sensor example exposed the shape and grounding errors. The local run now uses constrained response formatting, a shorter explicit prompt, and the exact-quote validator. |
