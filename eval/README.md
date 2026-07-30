# Lineage v0 evaluation

`results.json` is the checked-in output of the deterministic, model-free evaluator:

```console
uv run --python 3.13 python -m lineage.evaluation
```

The harness covers one seeded good, cosmetic, harmful, and ambiguous change;
field-disjoint and overlapping rebases; deterministic canary balance; and planted
regression rollback. The corpus is synthetic and small, so these results demonstrate
invariants rather than broad domain validity.

