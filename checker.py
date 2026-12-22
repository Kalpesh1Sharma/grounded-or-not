"""Check support for short policy claims using whole-statement matches."""

import argparse
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from review import format_review


CONTRACTIONS = {
    "can't": "cannot",
    "don't": "do not",
    "doesn't": "does not",
    "didn't": "did not",
    "won't": "will not",
    "isn't": "is not",
    "aren't": "are not",
    "mustn't": "must not",
    "shouldn't": "should not",
}
EQUIVALENCES = {
    "prior to": "before",
    "subsequent to": "after",
    "in the event that": "if",
}

# Require whitespace after punctuation and keep abbreviations like U.S. intact.
SENTENCE_BREAK = re.compile(r"(?<!\b[a-z]\.[a-z]\.)(?<=[.!?])(\s+)", re.IGNORECASE)
# A blank line after a colon can still introduce a qualified list.
PARAGRAPH_BREAK = re.compile(r"(?<=[^:\s])[ \t\r]*\n\s*\n")
LIST_MARKER = re.compile(r"^[ \t]*(?:[-*•]|\d+[.)])[ \t]+", re.MULTILINE)
QUALIFIER = re.compile(
    r"\b(if|unless|only|except|when|provided|subject to|as long as|in the event that"
    r"|not|never|no|cannot|\w+n['’]t)\b",
    re.IGNORECASE,
)
BACK_REFERENCE = re.compile(r"(this|that|these|those|it)\b", re.IGNORECASE)
EXCLUSION = re.compile(
    r"\b(?:(?:is|are) (?:excluded|ineligible)|(?:does|do) not qualify)[.!]?$"
    r"|^exclusions apply to\b", re.IGNORECASE,
)
GENERIC_HEADINGS = {"benefits", "information", "details", "overview"}


@dataclass(frozen=True)
class _Statement:
    text: str
    scope: str = ""
    passage: str = ""

    @property
    def evidence(self):
        return self.passage or self.text


def split_sentences(item: str) -> list[str]:
    """Keep a qualifying follow-up, such as 'This applies only ...', attached."""
    # Keep the original whitespace when rejoining two sentences.
    parts = SENTENCE_BREAK.split(item)
    sentences = [parts[0]]
    for separator, sentence in zip(parts[1::2], parts[2::2]):
        follow_up = BACK_REFERENCE.match(sentence) and QUALIFIER.search(sentence)
        if follow_up or (EXCLUSION.search(sentence) and not sentences[-1].endswith("?")):
            sentences[-1] += separator + sentence
        else:
            sentences.append(sentence)
    return sentences


def _plain_statements(text: str):
    """Reuse the ordinary sentence and list boundaries outside headed lists."""
    for paragraph in PARAGRAPH_BREAK.split(text.strip()):
        if re.search(r":[ \t]*\r?\n", paragraph):
            yield _Statement(paragraph.strip())
            continue
        for item in LIST_MARKER.split(paragraph):
            if item.strip():
                for sentence in split_sentences(item.strip()):
                    yield _Statement(sentence)


def _parse(text: str):
    """Keep a list's scope separate from the exact source span used as evidence."""
    lines = text.splitlines(keepends=True)
    start = 0
    for i, line in enumerate(lines):
        heading = line.strip()
        if i < start or not heading or LIST_MARKER.match(line) or heading.endswith((".", "!", "?")):
            continue
        if line[0].isspace() and i and lines[i - 1].strip():
            continue  # A wrapped bullet can end just before the next bullet.
        first = i + 1
        while first < len(lines) and not lines[first].strip():
            first += 1
        if first == len(lines) or not LIST_MARKER.match(lines[first]):
            continue

        yield from _plain_statements("".join(lines[start:i]))
        scope = normalize(heading.lstrip("# ").rstrip(":"))
        if scope in GENERIC_HEADINGS:
            scope = ""
        start = first
        while start < len(lines) and LIST_MARKER.match(lines[start]):
            end = start + 1
            # Indented continuation lines belong to the current bullet.
            while (end < len(lines) and lines[end].startswith((" ", "\t"))
                   and lines[end].strip() and not LIST_MARKER.match(lines[end])):
                end += 1
            item = LIST_MARKER.sub("", "".join(lines[start:end]), count=1).strip()
            if scope:
                # Include any intervening bullets verbatim. Never splice quotes.
                yield _Statement(item, scope, "".join(lines[i:end]).strip())
            else:
                yield from _plain_statements(item)
            start = end
            while start < len(lines) and not lines[start].strip():
                start += 1
    yield from _plain_statements("".join(lines[start:]))


def extract_claims(text: str) -> list[str]:
    """Return the original passages, including any governing list headings."""
    return [statement.evidence for statement in _parse(text)]


def normalize(text: str) -> str:
    """Keep numbers, units, qualifiers and negations in the comparison."""
    text = " ".join(text.lower().split()).rstrip(".!").replace("’", "'")
    for contraction, expanded in CONTRACTIONS.items():
        text = re.sub(r"\b" + re.escape(contraction) + r"\b", expanded, text)
    return text


def canonicalize(text: str) -> str:
    for phrase, replacement in EQUIVALENCES.items():
        text = re.sub(r"\b" + re.escape(phrase) + r"\b", replacement, text)
    return text


# Whole statements only. The single capture is the value, never its currency or unit.
FIXED_PRICE = re.compile(r"(?:[a-z]+ ){1,6}(?:is|costs?) [$€£₹] ?([0-9]+(?:\.[0-9]+)?)")
FIXED_DURATION = re.compile(
    r"(?:[a-z]+ ){1,6}(?:takes?|(?:window|period|duration|time) is) "
    r"([0-9]+(?:\.[0-9]+)?) (?:(?:business |calendar )?days?|hours?|weeks?|months?)"
)
NON_FIXED = re.compile(
    r"\b(?:can|may|might|could|usually|typically|normally|approximate(?:ly)?|"
    r"estimates?|estimated|average|minimum|maximum|deadlines?|before|after|within|until)\b"
)


def _numeric_conflicts(keys):
    groups = {}
    for scope, text in keys:
        match = FIXED_PRICE.fullmatch(text) or FIXED_DURATION.fullmatch(text)
        if not match or QUALIFIER.search(text) or NON_FIXED.search(text) or NON_FIXED.search(scope):
            continue
        # Keep all surrounding text, including the attribute and qualifiers.
        attribute = (scope, text[:match.start(1)], text[match.end(1):])
        groups.setdefault(attribute, {})[(scope, text)] = Decimal(match[1])

    for statements in groups.values():
        if len(set(statements.values())) > 1:
            yield from statements


class _Statements:
    """Index complete statements and flag a narrow class of direct conflicts."""

    def __init__(self, statements):
        self.exact = {}
        self.paraphrases = {}
        for statement in statements:
            key = normalize(statement.text)
            if key and not key.endswith("?"):
                self.exact.setdefault((statement.scope, key), statement.evidence)
                self.paraphrases.setdefault((statement.scope, canonicalize(key)), (statement.scope, key))

        self.conflicts = dict.fromkeys(
            _numeric_conflicts(self.exact), "Conflicting fixed values for the same policy attribute."
        )
        # Only pair "X is/are not Y" with the full positive statement "X is/are Y".
        for scope, key in self.exact:
            negative = re.fullmatch(r"([a-z]+ (?:is|are)) not ([a-z]+)", key)
            if negative:
                positive = f"{negative[1]} {negative[2]}"
                if (scope, positive) in self.exact:
                    reason = "Conflicting statements affirm and deny this claim."
                    self.conflicts[scope, key] = self.conflicts[scope, positive] = reason

    def match(self, claim: _Statement) -> tuple[str | None, str]:
        text = normalize(claim.text)
        key = (claim.scope, text)
        reason = "Matched the reference after normalization."
        if key not in self.exact:
            key = self.paraphrases.get((claim.scope, canonicalize(text)))
            reason = "Matched the reference using approved phrase equivalences."
        if key is None:
            return None, "Insufficient evidence. No complete reference statement matched."
        if key in self.conflicts:
            return None, self.conflicts[key]
        return self.exact[key], reason


def check_grounding(reference: str, answer: str) -> list[dict]:
    """Return one verdict per claim, preferring direct matches over paraphrases."""
    policy = _Statements(_parse(reference))
    return [result for _, result in _ground_answer(policy, answer)]


def _ground_answer(policy: _Statements, answer: str):
    def check_claim(claim: _Statement) -> dict:
        evidence, reason = policy.match(claim)
        if claim.scope:
            reason += f' Answer scope "{claim.scope}".'
        return {
            "claim": claim.text,
            "verdict": "SUPPORTED" if evidence else "UNSUPPORTED",
            "evidence": evidence,
            "reason": reason,
        }

    for claim in _parse(answer):
        whole = check_claim(claim)
        # Only split the answer when a clause has its own complete policy statement.
        if (not claim.scope and ";" in claim.text and not whole["evidence"]
                and not QUALIFIER.search(claim.text)):
            parts = [_Statement(s.strip()) for s in claim.text.split(";") if s.strip()]
            checked = [(part, check_claim(part)) for part in parts]
            if any(result["evidence"] for _, result in checked):
                yield from checked
                continue
        yield claim, whole


def check_required_facts(reference: str, answer: str, required_facts: list[str]) -> list[dict]:
    """Check only caller-supplied facts, each supplied as one complete statement."""
    return _check_with_facts(reference, answer, required_facts)["completeness"]


def _check_with_facts(reference: str, answer: str, required_facts: list[str]) -> dict:
    policy = _Statements(_parse(reference))
    checked = list(_ground_answer(policy, answer))
    grounding = [result for _, result in checked]
    # Use the same answer boundaries as grounding, including independent clauses.
    reply = _Statements(claim for claim, _ in checked)
    results = []
    for fact in required_facts:
        units = list(_parse(fact))
        requirement = units[0] if len(units) == 1 else _Statement(fact)
        reference_evidence, reason = policy.match(requirement)
        answer_evidence = None
        if not reference_evidence:
            status = "UNVERIFIED_REQUIREMENT"
        else:
            answer_evidence, _ = reply.match(requirement)
            if answer_evidence:
                status = "PRESENT"
                reason = "Matched both the reference and the answer."
            else:
                status = "NOT_FOUND"
                reason = "No unambiguous answer match. Unrecognized paraphrases may be missed."
        results.append({
            "fact": fact,
            "status": status,
            "reference_evidence": reference_evidence,
            "answer_evidence": answer_evidence,
            "reason": reason,
        })
    return {"grounding": grounding, "completeness": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "answer"):
        group = parser.add_mutually_exclusive_group()
        group.add_argument(f"--{name}", help=f"Direct {name} text")
        group.add_argument(f"--{name}-file", type=Path, help=f"UTF-8 {name} file")
    parser.add_argument("--required-fact", action="append",
                        help="Check one required statement (repeatable)")
    parser.add_argument("--format", choices=("json", "review"), default="json",
                        help="Output JSON (default) or a readable review with candidate text")
    args = parser.parse_args()

    def display(reference, output):
        if args.format == "json":
            print(json.dumps(output, indent=2))
        elif args.required_fact:
            print(format_review(extract_claims(reference), **output))
        else:
            print(format_review(extract_claims(reference), output))

    inputs = (args.reference, args.reference_file, args.answer, args.answer_file, args.required_fact)
    if all(value is None for value in inputs):
        examples = Path(__file__).with_name("examples.json")
        for index, case in enumerate(json.loads(examples.read_text(encoding="utf-8"))):
            if index and args.format == "review":
                print()
            print(case["name"])
            display(case["reference"], check_grounding(case["reference"], case["answer"]))
        return

    def read_input(text, path):
        if path is not None:
            try:
                # Preserve source line endings in multiline evidence.
                with path.open(encoding="utf-8-sig", newline="") as source:
                    return source.read()
            except (OSError, UnicodeError) as error:
                parser.error(f"Cannot read {path}: {error}")
        if text is None:
            parser.error("Supply both a reference and an answer, as text or files.")
        return text

    reference = read_input(args.reference, args.reference_file)
    answer = read_input(args.answer, args.answer_file)
    if args.required_fact:
        output = _check_with_facts(reference, answer, args.required_fact)
    else:
        output = check_grounding(reference, answer)
    display(reference, output)


if __name__ == "__main__":
    main()
