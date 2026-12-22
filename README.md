# Grounded or Not

Check a support answer against a policy. The CLI needs only Python 3.10+
and the standard library. The optional dashboard adds Streamlit.

## Run

```sh
python checker.py
python checker.py --reference "Pay prior to pickup." --answer "Pay before pickup."
python checker.py --reference-file policy.txt --answer-file answer.txt --format review
```

With no inputs the checker runs five examples, including a contradiction and
an off-topic answer. Custom checks accept text, UTF-8 files or a mix. The default
JSON array matches the list returned by `check_grounding(reference, answer)`.
Each result gives the claim, verdict, original evidence and reason.

- **SUPPORTED** means a complete policy statement matched without a detected conflict.
- **UNSUPPORTED** means insufficient evidence. The claim may still be true.

## Optional web demo

From the repository root, run these commands in a virtual environment.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The dashboard starts with `policy.txt`, `answer.txt` and two editable required
facts. Pick an example or **Custom text**, enter one optional fact per line
and select **Check Grounding**. Only `NOT_FOUND` facts count as missing.
The JSON download follows the CLI format. The app keeps inputs in session
memory and writes no submissions to disk. On a hosted demo, the server
processes the text you submit.

For [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy),
select `Kalpesh1Sharma/grounded-or-not`, branch `main`, and entry point
`app.py` once the web files are on GitHub. The demo was tested on Python 3.13.

## Review an answer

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

Verification runs first. Only the review formatter uses `difflib.SequenceMatcher`.
It ignores common words and standalone amounts during retrieval, then shows
text differences including amounts. It can rank a list passage by its last
line and displays the entire passage. Candidates must score above 0.5. Similar
wording can retrieve the wrong rule, so a candidate never counts as evidence.

## Optional required facts

```sh
python checker.py --reference "Pay prior to pickup. Bring ID." --answer "Pay before pickup." --required-fact "Pay before pickup." --required-fact "Bring ID."
```

Supply one statement per flag to receive separate `grounding` and `completeness`
arrays. In Python, `check_required_facts(reference, answer, required_facts)`
checks only the supplied list, in order. The example returns these first two statuses.

| Status | Meaning |
| --- | --- |
| `PRESENT` | Both policy and answer establish the fact. |
| `NOT_FOUND` | The policy establishes it, but the answer omits it, uses an unrecognized paraphrase or contains a detected conflict. |
| `UNVERIFIED_REQUIREMENT` | The policy lacks clear support, even if the answer repeats it. |

## How verification works

- **Context.** Keep direct follow-ups like “Opened products are excluded”
  attached to the previous sentence within a paragraph or bullet. Keep
  semicolon-connected policy clauses together. Split answer clauses only
  when an independent match exists and no recognized restriction prevents it.
- **Headings.** A heading immediately above a list, with or without a colon,
  scopes each item. Use the same heading and bullet structure in the answer
  or required fact. Evidence runs verbatim from the heading through the matched
  item, including intervening bullets. Benefits, Information, Details and
  Overview are treated as organizational labels.
- **Matching.** Normalize case, whitespace, final periods and exclamation marks,
  and common negative contractions. Prefer exact matches, then allow
  “prior to” / “before”, “subsequent to” / “after”, and
  “in the event that” / “if”. Questions cannot supply evidence.
- **Conflicts.** Block both sides of simple “X is Y” / “X is not Y” pairs
  with single-word subjects and predicates, also allowing “are”. For short
  fixed prices and durations, compare values with `Decimal` only when the
  surrounding wording, heading, currency and unit match. “The fee is $5”
  conflicts with “The fee is $10” but $5 and $5.00 are equal for this check.
  The check never creates a new match. Ranges, deadlines and recognized
  estimates are skipped.

## Tests and evaluation

```sh
python -m unittest -v
python evaluate.py
```

[evaluate.py](evaluate.py) includes the nine reference–answer pairs and
human labels. The tests also cover context, conflict controls, completeness
and verdict preservation across output formats.

| Result | Before semicolon fix | Current |
| --- | ---: | ---: |
| Correct verdicts | 7/9 | 8/9 |
| True positives / true negatives | 1 / 6 | 1 / 7 |
| False positives / false negatives | 1 / 1 | 0 / 1 |

Case 5 improved because the 30-day refund rule now retains its exclusion for
opened products. Case 8 still misses “Delivery costs nothing” for “Shipping
is free.” The original tests already covered this pair. This small set guided
the fix and **is not a representative benchmark**.

## Limitations

- Keeping clauses together favors precision over recall. “Pickup is free” can
  be missed when the policy adds an independent fact after a semicolon.
  In case 9 the invented bonus makes the entire compound answer unsupported.
- An unrelated exclusion can attach to the previous sentence. Distant
  exceptions, nested lists and unusual formatting may lose context. An
  unfamiliar generic heading can also make a valid bare claim fail.
- Conflict checks cover only narrow English forms. Different wording,
  implicit scopes and unusual estimates can cause missed or spurious conflicts.
  The checker cannot decide which policy takes precedence.

I would next measure missed matches and false positives on a larger set of
independently labelled policies before extending the rules.
