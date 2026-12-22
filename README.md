# Grounded or Not

Check a support answer against a policy, one claim at a time. Requires Python
3.10+ and uses only the standard library. All processing is local.

## Run

Run all five examples from `examples.json` with one command. They cover a
supported paraphrase, an invented benefit, a mixed answer, a contradiction
and an off-topic answer.

```sh
python checker.py
```

To check your own answer, supply text, UTF-8 files, or one of each.

```sh
python checker.py --reference "Pay prior to pickup." --answer "Pay before pickup."
python checker.py --reference-file policy.txt --answer-file answer.txt
```

By default, custom checks print a JSON array. In Python, `check_grounding(reference, answer)`
from `checker.py` returns the same list of results. Each result contains the
original claim, a verdict, the matching reference text (or `null`), and a reason.

- **SUPPORTED** means the checker found a matching statement.
- **UNSUPPORTED** means the checker found insufficient evidence. The claim may
  still be true.

## Review an answer

Add `--format review` to any command, including the examples. The report shows
claim counts, verdicts, evidence, reasons and any requested completeness checks.
Use `--format json` or omit the flag for the original JSON output.

```sh
python checker.py --format review --reference "Refunds take 7 business days." --answer "Refunds take 7 days."
```

```text
Claims  1 total | 0 supported | 1 unsupported

1. UNSUPPORTED  Refunds take 7 days.
   Evidence  None
   Reason    Insufficient evidence. No complete reference statement matched.
   Candidate (review only)  Refunds take 7 business days.
   Difference  Candidate only "business"
```

**Verification runs first.** Similar wording can hide a changed amount or
negation. Only the review formatter uses `difflib.SequenceMatcher` to find a
passage worth reading. A candidate never supplies evidence or changes a verdict.

The search scores wording, ignoring common words and standalone amounts.
It can use the last line of a list passage to find a match, but shows the full
passage. Scores must exceed 0.5. The differences include amounts and common
words. Similar rules can yield the wrong candidate, and paraphrases can be missed.

## Optional required facts

Choose which facts matter for the particular customer question. Pass one
complete statement per `--required-fact`. No policy facts are mandatory by
default. The option works with both text and file inputs.

```sh
python checker.py --reference "Pay prior to pickup. Bring ID." --answer "Pay before pickup." --required-fact "Pay before pickup." --required-fact "Bring ID."
```

This returns a JSON object with the usual `grounding` array and a
`completeness` array. The first fact is `PRESENT` and the second is
`NOT_FOUND`. In Python, `check_required_facts(reference, answer, required_facts)`
takes a list of statements and returns the completeness results in input order,
including the matching evidence and a reason.

| Status | Meaning |
| --- | --- |
| `PRESENT` | The policy establishes the fact and the answer includes it. |
| `NOT_FOUND` | The policy establishes the fact, but the answer has no clear match. The answer might omit it, paraphrase it beyond the rules, or directly conflict with itself. |
| `UNVERIFIED_REQUIREMENT` | The policy lacks clear support for the requested fact, even if the answer repeats it. |

## How it works

1. Keep direct follow-ups such as “Opened products are excluded” with the
   preceding sentence in the same paragraph or bullet. Keep policy clauses
   joined by semicolons together.
2. For a headed list, match each item under its heading, with or without a
   colon. A bare claim cannot use a members-only benefit. Evidence spans the
   original heading through the matched bullet, including intervening items.
   The labels Benefits, Information, Details and Overview add no restriction.
3. Look for an exact match after normalizing case, whitespace, trailing periods
   and exclamation marks, and common negative contractions. Questions in the
   reference cannot serve as evidence.
4. If needed, compare whole statements again using three whole-phrase rules
   defined in `EQUIVALENCES`.
5. If a whole answer statement fails to match, consider its semicolon-separated
   clauses individually. Report them separately only when at least one matches
   a complete policy statement and the answer contains no recognized condition
   or negation. Never split the reference at a semicolon.

| Phrase | Treated as |
| --- | --- |
| prior to | before |
| subsequent to | after |
| in the event that | if |

Keyword overlap never establishes support. For example, changing “within 30
days” to “within 60 days” or dropping “only for members” breaks the match.

The checker also guards against a narrow conflict. If the policy contains
both “Shipping is free” and “Shipping is not free,” neither statement can
serve as evidence. Both get `UNSUPPORTED` with a conflict reason. This rule
requires two whole normalized statements with the same single-word subject
and predicate, joined by “is” or “are,” differing only by “not.” It also
applies when verifying required facts against the policy and answer.

## Tests

```sh
python -m unittest -v
```

The suite checks all five examples, changes in meaning, claim boundaries,
exclusions, evidence selection, required facts, explicit conflicts, empty inputs
and both CLI output formats. It also checks that rendering a review leaves
all nine evaluation results unchanged.

## Nine-case evaluation

Run the following command to compare each current verdict with its human
label. [evaluate.py](evaluate.py) contains all nine reference–answer pairs
and expected verdicts. Each label covers the whole answer. The script prints
mismatches and the total separately from the automated tests.

```sh
python evaluate.py
```

Case 5 exposed a false positive. The policy said “Refunds are available within
30 days; opened products are excluded.” Splitting at the semicolon let the
first clause support an unconditional refund claim. Keeping the policy statement
intact preserves the restriction regardless of its wording. An identical answer
still matches and returns the full statement as evidence.

| Result against human labels | Before semicolon fix | Current |
| --- | ---: | ---: |
| Correct verdicts | 7/9 | 8/9 |
| True positives | 1 | 1 |
| True negatives | 6 | 7 |
| False positives | 1 | 0 |
| False negatives | 1 | 1 |

Only case 5 changed. Case 8, “Shipping is free” → “Delivery costs nothing,”
remains a false negative. The original test suite already covered this pair
as a known limitation. This small set guided the fix and is **not a
representative benchmark**.

## Limitations and next step

Keeping policy clauses together favors precision at the cost of recall.
For example, if the policy says “Pickup is free; shipping costs $3.50,” the
checker will reject “Pickup is free” on its own unless the policy also states
it separately. The clauses happen to be independent here, but punctuation
alone cannot establish that.

A compound answer can get one verdict for several facts. In case 9, the
unsupported $10 bonus makes the whole answer unsupported, even though the
five-day refund time is correct. Abbreviations and unusual formatting can
also confuse splitting.

- **Context.** An unrelated exclusion can attach to the previous sentence.
  Distant restrictions, nested lists and unusual wording can escape detection.
  Unknown headings are treated as scope, so even an organizational heading
  can cause a missed match. Use the same heading and bullet structure for
  a scoped answer or required fact.
- **Conflicting policies.** Different amounts, multiword statements, exceptions
  and competing rules can escape the narrow negation check. The checker cannot
  decide which policy takes precedence.
- **Unrecognized paraphrases.** A valid restatement can be marked
  `UNSUPPORTED` or count as `NOT_FOUND`, as in case 8.

My next step would be to label a small set of real-world policy examples and
measure false positives and missed matches before adding more rules.
