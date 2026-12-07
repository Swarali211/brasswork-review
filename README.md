# Brasswork Makerspace review

A local review queue for makerspace applications. The pipeline checks workshop rules and drafts notes. Staff record and revise every decision in the review app.

## Run locally

Use Python 3.9 or newer with IANA time-zone data. On a Python installation without system time-zone data, install it with `python -m pip install tzdata`. The data folder is the original `data/` directory supplied with the assignment. Keep it separate from the generated output folder.

```sh
DATA="/path/to/Brasswork_Take_Home_Task 2/data"

python3 pipeline.py --input "$DATA" --output output-offline --offline
python3 app.py --input "$DATA" --output output-offline
```

Open [the local review queue](http://127.0.0.1:8765/). Filter by area or current decision, or search by name or ID. Open a record to see the original application, rule checks, and draft. Enter a reason when declining. Each saved decision adds an event. The CSV export contains the full event history in order. The database defaults to `decisions.sqlite3` in the chosen output directory and can be placed elsewhere with `--db`.

## Model-backed run

Export the settings listed in `.env.example` using your shell. The base URL is the provider's OpenAI-compatible API base, commonly ending in `/v1`. If your provider requires authentication, export its API key in `LLM_API_KEY`. Keep the key outside Git.

```sh
python3 pipeline.py --input "$DATA" --output output
python3 evaluate.py --input "$DATA" --output output/eval.md --runs 2
python3 app.py --input "$DATA" --output output
```

A draft's `drafted_by` field identifies model, offline, and fallback drafts. A model run exits with an error if every draft fell back. The evaluation reports the source counts alongside agreement, mismatches, run-to-run changes, and latency. To measure the offline baseline, pass `--offline` to `evaluate.py` and use a separate output path.

## Verification

```sh
python3 -m unittest -v
```

The tests cover bad rows, resubmissions across offsets, exactly 60 minutes of overlap, induction expiry, the chat-completions contract, evidence verification, and recording and exporting staff decisions.
