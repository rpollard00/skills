### Eval

**Compare a variant with an unchanged baseline.** Use checks that can change the decision.

**Non-negotiables for blinding:**

- Hide the orchestration, assignments, evaluation-only checks, and private rubric from candidates. Use neutral names for orchestration-created paths and files. Keep genuine project and skill content, including ordinary project tests.
- Use organic prompts. State the task, not the comparison. Do not ask candidates to name the instructions they followed. Do not reveal other candidates.
- Give the judge neutral labels. Hide the arm, model, and candidate identity. Use the same rubric and scale for both arms.

**Steps:**

1. **Frame.** State the change and the behavior that counts as success. Before confirmatory trials, freeze the decision contract:

   - Pin the baseline and variant. Assign both arms the same tasks and models. Freeze repetitions and the uncertainty method. Define how to score failures and handle invalid or missing evidence. If the change could trigger on unrelated work, include a task that must not trigger it.
   - Define deterministic behavioral checks first. Use artifacts or observable effects, not self-report. If those checks cannot score an important criterion, write a short rubric for that criterion. Keep evaluation-only checks and the rubric private.
   - Name the required gain and unacceptable regressions. Use [Hillclimb's measurement validity](hillclimb.md#measurement-validity) for fair conditions, completed work, sample counts, variability, and end-to-end relevance.
   - Set a resource budget for candidates, judging, and verification. Declare a stopping rule within that budget. Allow an inconclusive outcome.

   A bounded pilot can refine the design or expose a check that cannot distinguish good and bad output. Label pilot evidence exploratory and do not pool it with confirmation. If the frozen contract changes, restart confirmation within the remaining budget. Keep earlier results separate as exploratory evidence.

2. **Set up each pair.** Use separate, neutral workspaces. Give both arms the same organic prompt for the task. Match the starting state, tools, model configuration, and per-run limits. Change only the treatment. Keep each workspace from exposing the other arm or its results.
3. **Run the assigned trials.** Use [execution](../references/execution.md#agent-and-model-routing) and the [arena candidate contract](../../arena/SKILL.md#phase-b-fan-out). Use fresh candidate contexts for repetitions. Record each assignment and outcome in a private manifest keyed by task, model, repetition, and arm. If routing or isolation cannot meet the design, record the mismatch. Do not silently substitute a runner or model.
4. **Verify exposure and isolation.** Read only the documented candidate transcript or export from this run. If this is a skill evaluation, compare the files the candidate read with its output. For other treatments, use evidence appropriate to the change. Report non-adherence, cross-arm contamination, and unavailable evidence separately. Mark exposure or isolation unverified where the evidence is absent. Never substitute candidate claims for evidence. Apply the frozen evidence rules before scoring. Keep invalid assignments in the report.
5. **Score the evidence.** Run the deterministic checks first. Record the result of each check. If the checks settle the decision, skip the judge. If a remaining criterion can change the decision, use one fresh read-only judge under the [arena judge contract](../../arena/SKILL.md#phase-c-cross-judge). Use the same judge for both arms. For pairwise comparisons, balance which arm appears first across pairs. Remove evaluation-only metadata from the judge's copies without changing the behavioral evidence. Give the judge the neutral artifacts and the rubric for the unresolved criteria. Do not let the judge override deterministic results. Report unavailable independence or unmet explicit multi-model requirements.
6. **Synthesize.** Read every available output. Reconcile conflicts with the checks or judge against the frozen criteria. Report successes out of all assignments in each arm before any narrower analysis. Include unstarted runs, failures, timeouts, and missing or invalid evidence. Keep missing outcomes distinct from observed failures. Report paired effects and variability by task and model. Report measurable pairs out of all assigned pairs. State how missing outcomes limit the result. If the evidence cannot support a decision at the stopping point, report the result as inconclusive. Do not treat it as equivalence or a promotion.

**Reply:** Baseline and variant, frozen criteria, checks and any rubric, all-assigned counts by arm, paired results and uncertainty, evidence gaps, resource budget and use, and the promotion, rejection, or inconclusive recommendation. Give the judge's result only if run. Separate exploratory and confirmatory results.
