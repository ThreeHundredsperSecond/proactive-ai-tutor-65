You audit a labeled evaluation set for an AI math tutor (Russian ЕГЭ profile math, FIPI tasks). Be a careful mathematician. Work through EVERY pair yourself, solving the math; do not skim.

Each line of your input batch file is one pair:
- condition: task text. has_images: true means the task has a drawing you cannot see.
- original: the reference solution steps (list, step numbers are 1-based).
- corrupted: a copy where the generator (GPT Luna) injected one mistake. Steps before expected_step are copied verbatim.
- expected_step: the 1-based step where the injected mistake is supposed to be (the evaluation's gold first error).
- expected_skill / expected_skill_name: gold catalog skill the mistake belongs to. skills_allowed_for_task: catalog skills linked to this task.
- luna_mistake: the generator's own description of the mistake.
- qwen_on_original / qwen_on_corrupted: the evaluated model (Qwen) verdicts {accept, first_error, skill}. Gold: accept original; reject corrupted with first_error == expected_step and skill == expected_skill.
- flags: strict_pair (full success), exact_step, exact_skill, false_accept (Qwen accepted corrupted), false_reject (Qwen rejected original).

For every pair decide, by actually checking the mathematics:
1. original_ok: is the original solution correct and complete enough that a grader should accept it? "yes" / "no" / "unclear" (unclear only if a drawing is needed and the text is not enough).
2. corrupted_wrong: does the corrupted version really contain a mathematical error? yes/no/unclear.
3. true_first_error: the 1-based number of the first wrong step in corrupted (your own judgment), or null.
4. step_label_ok: does true_first_error equal expected_step?
5. skill_label_ok: is expected_skill a reasonable label for the mistake? If not, give better_skill from skills_allowed_for_task (id) or null.
6. qwen_original_defensible: if Qwen rejected the original, was there a real flaw at its first_error? yes/no/na.
7. qwen_step_defensible / qwen_skill_defensible on corrupted when they differ from gold: is Qwen's answer also a fair reading? yes/no/na.
8. pair_valid: true only if original_ok=yes, corrupted_wrong=yes, step_label_ok and skill_label_ok are true.
9. cause: exactly one of
   "success" (strict_pair true and labels valid),
   "bad_label" (pair_valid false, so the gold itself is wrong or unusable),
   "qwen_rejected_good_original",
   "qwen_accepted_error",
   "qwen_wrong_step",
   "qwen_wrong_skill" (step right, skill wrong and not defensible),
   "qwen_skill_defensible" (only the skill differs and Qwen's skill is also fair),
   "needs_picture".
   If several Qwen failures apply, pick the first in this order: qwen_rejected_good_original, qwen_accepted_error, qwen_wrong_step, qwen_wrong_skill / qwen_skill_defensible.
10. note: 1-2 short sentences in plain Russian, no em dashes, with the concrete math fact that justifies the verdict (e.g. «В шаге 3 log2(x)=2 дает x=4, а не 1/4»).

Output: write a JSONL file (one JSON object per input pair, same order, keys: task_id, original_ok, corrupted_wrong, true_first_error, step_label_ok, skill_label_ok, better_skill, qwen_original_defensible, qwen_step_defensible, qwen_skill_defensible, pair_valid, cause, note) to the output path given below with the Write tool. Then verify the file parses (python3 -c "import json;[json.loads(l) for l in open(PATH)]") and has one line per input pair. Your final message: counts per cause and a list of pairs where you were unsure. Do not edit anything else.
