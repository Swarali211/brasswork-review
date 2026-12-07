# Brasswork Makerspace review

A local review queue for makerspace applications. The pipeline checks workshop rules and drafts notes. Staff record and revise every decision in the review app.

## Screen recording

[Watch the review app walkthrough (2 min 40 sec)](demo/brasswork-review.mov).

## Review the included model run

From the repository root, point the app at the original assignment data and the checked-in outputs. No model server or API key is needed to open the queue.

```sh
python3 app.py --input "/path/to/Brasswork_Take_Home_Task 2/data" --output output
```

Open [the local review queue](http://127.0.0.1:8765/). Search for `APP-90272` and select **Review**. The electronics bench record shows a 120-minute availability overlap and no current induction. Compare the original application with the reviewer draft, record a staff decision, and use **Export decisions CSV** to see the saved event.

## Run the offline pipeline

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

## Local model used for the included run

- Model: Qwen2.5 1.5B Instruct, served as `qwen2.5:1.5b-instruct`.
- Quantization: Q4_K_M GGUF, obtained from the Ollama model registry.
- Runtime: llama.cpp server 1.1.0-dev, commit `59b716523`.
- Hardware: Apple M5 CPU (4 inference threads), 16 GB unified memory.
- Evaluation: see [the generated report](output/eval.md) for measured agreement, variability, and draft latency.

For a compatible local GGUF, start the runtime separately.

```sh
llama-server --model /path/to/model.gguf --alias qwen2.5:1.5b-instruct --port 11435
export LLM_BASE_URL=http://127.0.0.1:11435/v1
export LLM_MODEL=qwen2.5:1.5b-instruct
export LLM_JSON_MODE=1
```

The local run opts into JSON Schema response formatting. Leave `LLM_JSON_MODE` unset when running against an endpoint that does not support that option. The local model produced variable tags and review flags. In these runs the keyword baseline achieved higher tag agreement, while the model generated narrative notes. The report is a small-sample comparison against the provided labels. A hosted-model benchmark was not run.

## Verification

```sh
python3 -m unittest -v
```

The tests cover bad rows, resubmissions across offsets, exactly 60 minutes of overlap, induction expiry, the chat-completions contract, evidence verification, and recording and exporting staff decisions.
