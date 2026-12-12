# Evaluating Veyra

A language is only "better" if it is measurably better at something. Veyra's claim (spec 1.4) is narrow and testable:

> Changing a robot design in Veyra takes fewer manual edits, and catches more consequential mistakes before fabrication, than doing the same change with separate tools.

This document defines two experiments. Experiment A already runs. Experiment B needs the real arm and milestones M2–M3.

## Experiment A: bug detection (runs today)

**Question.** Which realistic robotics mistakes does Veyra catch before code runs, compared with plain Python?

**Method.** Each fixture in [`benchmarks/bugs/`](../benchmarks/bugs) is one mistake written twice, in Veyra and in typical Python. `python benchmarks/run_bug_benchmark.py --write` runs both and records the outcomes.

**Current result.** See [`benchmarks/RESULTS.md`](../benchmarks/RESULTS.md): Veyra caught or prevented 11/11; plain Python caught 2/11 at run time and gave a silently wrong answer in 9/11.

**Threats to validity.** These are stated in RESULTS.md and must be repeated wherever the result is quoted:

- The fixtures were written by the people who built Veyra.
- The Python baseline uses no units library.
- The result shows that Veyra covers these classes of mistakes. It does not show how often they happen.

**How to make it stronger:**

1. Add a `pint` column, so the baseline is the best Python can do and not the worst.
2. Collect mistakes from **real** sources: your own git history, robotics forum posts, and issue trackers of open-source arm projects. Rewrite each one as a fixture without changing it to suit Veyra. Report how many of those Veyra catches, including the ones it misses.
3. Ask two or three other people to write fixtures without seeing Veyra's implementation.

## Experiment B: the forearm revision (needs M2–M3 and the real arm)

**Question.** When the forearm goes from 180 mm to 220 mm, how much manual work does each workflow need, and what does each catch?

**Baseline workflow.** Your current tools: CAD (for example Fusion), slicer, Arduino or Python code, and any spreadsheet you use for torque.

**Veyra workflow.** Edit one constant, then run `veyra impact`, `veyra build` and the simulation.

**Protocol.**

1. Before starting, write down which artifacts must change: CAD part, STL, kinematics constants in code, torque check, motion targets.
2. Do the revision in the baseline workflow first, timing it with a stopwatch and logging every edit.
3. Reset, then do the same revision in Veyra.
4. In both workflows, plant the same two mistakes before starting (for example, forget to update the link length in the inverse-kinematics code, and use a servo whose torque is too low). Record which workflow catches each one, and when.
5. Print the part, assemble it, run the reach task, and measure the actual tool position with calipers against the prediction.

**Data to record:**

| Measure | Baseline | Veyra |
|---|---|---|
| Manual edits (count) | | |
| Files touched | | |
| Wall-clock time to consistent artifacts (min) | | |
| Planted mistakes caught before printing | /2 | /2 |
| When each was caught (design / print / test) | | |
| Predicted vs measured tool position (mm) | | |

**Honesty rules (spec 18.6).**

- Do not set a target improvement before collecting the baseline.
- Report the run where Veyra did worse, if there is one.
- One person doing one revision is a case study, not a statistically significant result. Say so. Repeating it with a second change (for example a new servo) or a second person makes it stronger.

## What to claim, and what not to

| Fine to claim | Not established |
|---|---|
| "Veyra caught all 11 benchmark mistakes before run time; plain Python silently miscomputed 9." | "Veyra prevents robot bugs." |
| "In one forearm revision, Veyra needed N edits versus M." | "Veyra makes robotics X times faster." |
| "Tolerance analysis showed shoulder play causes about 99% of the tip error at the studied pose." | "The arm is accurate to ±1.3 mm." That needs a measurement. |
