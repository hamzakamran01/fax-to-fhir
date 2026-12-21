# evals

Synthetic dataset generator, ground truth, eval runner and reports. Design and rules: [docs/EVALS.md](../docs/EVALS.md).

| Path                 | Content                                   | In git                      |
| -------------------- | ----------------------------------------- | --------------------------- |
| `src/faxfhir_evals/` | generator, runner, metrics, report code   | yes                         |
| `baselines/`         | accepted metric baselines for the CI gate | yes                         |
| `reports/<version>/` | published release reports                 | yes (release reports only)  |
| `datasets/`          | generated documents and ground truth      | no (reproducible from seed) |
| `reports/out/`       | local scratch reports                     | no                          |

```bash
just data-gen     # Synthea patients -> referral cases and ground truth (host, needs Java)
just data-build    # cases -> 340 documents, ground truth, owner kits, manifest (generator image)
just data-attach doc-42-real_world_capture-0000 scan.pdf   # register an owner capture
just eval-smoke   # CI gate: smoke split, replay mode
just eval-full    # held-out release run (requires --release, live providers)
```

The held-out split is never used for tuning. The loader refuses it without `--release`.
