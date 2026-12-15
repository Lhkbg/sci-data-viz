# Synthetic interface example

These values are synthetic and are not an official test case or result.

Compare `response` across `treatment` groups. Show raw observations, group sample sizes, 95% confidence intervals and adjusted pairwise significance where computable. Export PDF, SVG and 600 dpi PNG.

Expected command:

```bash
python scripts/run_pipeline.py \
  --case examples/example_case.json \
  --task examples/example_task.md \
  --out ./example-output \
  --work ./example-work
python scripts/validate_result.py ./example-output/result.json \
  --case examples/example_case.json --out-dir ./example-output
```

Expected output types: `result.json`, figures under `viz/`, plotted arrays under `plot_data/`, quality reports, captions, a normalized data snapshot and independently runnable code under `code/`. Numerical results are intentionally not prewritten here.
