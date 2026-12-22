"""Check support for short policy claims using whole-statement matches."""

import argparse
import json
import re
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


def split_sentences(item: str) -> list[str]:
    """Keep a qualifying follow-up, such as 'This applies only ...', attached."""
    # Keep the original whitespace when rejoining two sentences.
    parts = SENTENCE_BREAK.split(item)
    sentences = [parts[0]]
    for separator, sentence in zip(parts[1::2], parts[2::2]):
        if BACK_REFERENCE.match(sentence) and QUALIFIER.search(sentence):
            sentences[-1] += separator + sentence
        else:
            sentences.append(sentence)
    return sentences


def extract_claims(text: str) -> list[str]:
    """Keep wrapped lines together and split only at explicit boundaries."""
    claims = []
    for paragraph in PARAGRAPH_BREAK.split(text.strip()):
        # A heading can qualify every item below it. Keep the block together.
        if re.search(r":[ \t]*\r?\n", paragraph):
            claims.append(paragraph.strip())
            continue
        for item in LIST_MARKER.split(paragraph):
            # Either side of a semicolon can restrict the other.
            if item.strip():
                claims.extend(split_sentences(item.strip()))
    return claims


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


class _Statements:
    """Index complete statements and flag a narrow class of direct conflicts."""

    def __init__(self, statements):
        self.exact = {}
        self.paraphrases = {}
        for statement in statements:
            key = normalize(statement)
            if key and not key.endswith("?"):
                self.exact.setdefault(key, statement)
                self.paraphrases.setdefault(canonicalize(key), statement)

        # Only pair "X is/are not Y" with the full positive statement "X is/are Y".
        self.conflicts = set()
        for key in self.exact:
            negative = re.fullmatch(r"([a-z]+ (?:is|are)) not ([a-z]+)", key)
            if negative:
                positive = f"{negative[1]} {negative[2]}"
                if positive in self.exact:
                    self.conflicts.update((key, positive))

    def match(self, claim: str) -> tuple[str | None, str]:
        key = normalize(claim)
        if key in self.conflicts:
            return None, "Conflicting statements affirm and deny this claim."
        if key in self.exact:
            return self.exact[key], "Matched the reference after normalization."
        evidence = self.paraphrases.get(canonicalize(key))
        if evidence:
            return evidence, "Matched the reference using approved phrase equivalences."
        return None, "Insufficient evidence. No complete reference statement matched."


def check_grounding(reference: str, answer: str) -> list[dict]:
    """Return one verdict per claim, preferring direct matches over paraphrases."""
    return _ground_answer(_Statements(extract_claims(reference)), answer)


def _ground_answer(policy: _Statements, answer: str) -> list[dict]:
    def check_claim(claim: str) -> dict:
        evidence, reason = policy.match(claim)
        return {
            "claim": claim,
            "verdict": "SUPPORTED" if evidence else "UNSUPPORTED",
            "evidence": evidence,
            "reason": reason,
        }

    results = []
    for claim in extract_claims(answer):
        whole = check_claim(claim)
        # Only split the answer when a clause has its own complete policy statement.
        if ";" in claim and not whole["evidence"] and not QUALIFIER.search(claim):
            parts = [check_claim(part.strip()) for part in claim.split(";") if part.strip()]
            if any(part["evidence"] for part in parts):
                results.extend(parts)
                continue
        results.append(whole)
    return results


def check_required_facts(reference: str, answer: str, required_facts: list[str]) -> list[dict]:
    """Check only caller-supplied facts, each supplied as one complete statement."""
    return _check_with_facts(reference, answer, required_facts)["completeness"]


def _check_with_facts(reference: str, answer: str, required_facts: list[str]) -> dict:
    policy = _Statements(extract_claims(reference))
    grounding = _ground_answer(policy, answer)
    # Use the same answer boundaries as grounding, including independent clauses.
    reply = _Statements(result["claim"] for result in grounding)
    results = []
    for fact in required_facts:
        reference_evidence, reason = policy.match(fact)
        answer_evidence = None
        if not reference_evidence:
            status = "UNVERIFIED_REQUIREMENT"
        else:
            answer_evidence, _ = reply.match(fact)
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
                return path.read_text(encoding="utf-8-sig")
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
