# Draft evaluation

30 labelled cases × 2 runs. Sources: llm=60, offline=0, offline_fallback=0.
Model: qwen2.5:1.5b-instruct

- Exact tag-set agreement: 5/60 (8.3%)
- Micro tag precision: 37/104 (35.6%)
- Micro tag recall: 37/84 (44.0%)
- Micro tag F1: 74/188 (39.4%)
- Review flag agreement: 46/60 (76.7%)
- Run pairs with different tags: 8/30 (26.7%)
- Run pairs with different review flags: 6/30 (20.0%)
- Run pairs with different summaries: 21/30 (70.0%)
- Draft latency: mean 5158.71 ms, median 4903.51 ms, max 13400.56 ms

## Cases with mismatches

| Sample | Run | Missing tags | Extra tags | Review flag (expected → actual) |
| --- | ---: | --- | --- | --- |
| S01 | 1 | — | electronics | False → False |
| S01 | 2 | repair | — | False → False |
| S02 | 1 | software | electronics | False → False |
| S02 | 2 | software | electronics | False → False |
| S03 | 1 | repair | 3d_printing, electronics | False → False |
| S03 | 2 | repair | 3d_printing, electronics | False → True |
| S04 | 1 | repair | 3d_printing | False → False |
| S04 | 2 | repair | 3d_printing | False → False |
| S05 | 1 | software | 3d_printing, electronics | False → False |
| S05 | 2 | software | 3d_printing, electronics | False → False |
| S06 | 1 | software | 3d_printing, electronics | False → False |
| S06 | 2 | software | 3d_printing, electronics | False → True |
| S07 | 1 | textiles | 3d_printing, electronics | False → True |
| S07 | 2 | textiles | 3d_printing, electronics | False → False |
| S08 | 1 | repair | 3d_printing, electronics | False → False |
| S08 | 2 | repair | 3d_printing, electronics | False → False |
| S09 | 1 | repair | 3d_printing | False → False |
| S09 | 2 | repair | 3d_printing | False → True |
| S10 | 1 | — | laser_cutting | False → False |
| S10 | 2 | — | metalwork | False → False |
| S11 | 1 | woodworking | 3d_printing | False → False |
| S11 | 2 | woodworking | 3d_printing | False → False |
| S12 | 1 | metalwork | 3d_printing | False → False |
| S12 | 2 | metalwork | 3d_printing | False → False |
| S13 | 1 | — | electronics | False → False |
| S13 | 2 | — | electronics | False → False |
| S14 | 1 | software, textiles | 3d_printing, electronics | False → False |
| S14 | 2 | software, textiles | 3d_printing, electronics | False → True |
| S15 | 1 | textiles | electronics | False → False |
| S15 | 2 | textiles | electronics | False → False |
| S17 | 1 | repair | — | False → False |
| S17 | 2 | repair | — | False → False |
| S18 | 1 | metalwork | laser_cutting | False → False |
| S18 | 2 | metalwork | laser_cutting | False → False |
| S19 | 1 | metalwork, repair | 3d_printing, electronics | False → False |
| S19 | 2 | metalwork, repair | 3d_printing, electronics | False → False |
| S20 | 1 | textiles | electronics | False → False |
| S20 | 2 | software, textiles | 3d_printing, electronics | False → False |
| S21 | 1 | — | 3d_printing | False → False |
| S21 | 2 | — | 3d_printing | False → False |
| S22 | 1 | repair | 3d_printing | False → True |
| S22 | 2 | repair | 3d_printing | False → False |
| S23 | 1 | — | 3d_printing | False → False |
| S23 | 2 | woodworking | 3d_printing, electronics | False → False |
| S24 | 1 | — | 3d_printing | False → False |
| S24 | 2 | — | 3d_printing | False → False |
| S25 | 1 | textiles | 3d_printing, electronics | False → False |
| S25 | 2 | textiles | — | False → False |
| S26 | 1 | metalwork | — | False → False |
| S26 | 2 | metalwork | — | False → False |
| S27 | 1 | — | 3d_printing, electronics | True → False |
| S27 | 2 | — | — | True → False |
| S28 | 1 | woodworking | 3d_printing, electronics | True → False |
| S28 | 2 | woodworking | — | True → False |
| S29 | 1 | — | metalwork | True → False |
| S29 | 2 | — | electronics | True → False |
| S30 | 1 | — | — | True → False |
| S30 | 2 | — | — | True → False |
