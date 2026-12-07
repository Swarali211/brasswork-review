# Brasswork Makerspace review

Requires Python 3.9+ and the supplied assignment data folder. Run from this repository.

```sh
python3 pipeline.py --input "/path/to/data" --output output-offline --offline
```

The offline pipeline writes rejected rows, superseded submissions, rule checks, and reviewer drafts. It uses no network or credentials.
