# Judge calibration (T3.8, R43)

Set: `eval/judge_calibration.jsonl`, 42 (claim, context) pairs built by `scripts/judge_calibration.py` from the dev end-to-end run `dfe4b7171907406f9bb29581d0674c53`.

| Kind | Pairs | How built | Label |
|---|---|---|---|
| genuine | 14 | real claim and its cited chunks | `supported` when every number in the claim is in the context (draft rule) |
| perturbed | 14 | one number in a real claim changed | `contradicted` |
| mismatched | 14 | real claim with a chunk from another company | `not_in_context` |

**Labels are drafts (`label_status: draft`). They are not hand labels.** The owner must read every pair and approve or fix the label before this result counts. The perturbed and mismatched pairs are easy by design; the genuine pairs are the real test and the draft rule for them is weak.

## Result against the labels (owner-approved 2026-12-25) (judge: deepseek-reasoner, temperature 0)
- Agreement 41 of 42 = 0.976. Cohen's kappa 0.964.
- genuine 14 of 14, perturbed 13 of 14, mismatched 14 of 14.
- The one miss: pair `j36` (perturbed): judge said `not_in_context`, label `contradicted`.

## Status
The judge does **not** gate anything yet (R43). It gates only after the owner approves the labels and names an agreement level. Groundedness numbers in `m3_summary.md` are informational. The judge and the generator are the same underlying model (`deepseek-flash`), so family bias is not removed by calibration.



## Review note (2026-12-25)
There are no hard negatives (a right number for the wrong period or entity, or partial support). The false-supported rate is therefore unknown. Adding at least 10 hand-written hard negatives is open work.

