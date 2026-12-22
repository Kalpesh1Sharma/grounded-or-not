"""Read-only presentation of completed checks. Similarity is for retrieval only."""

from difflib import SequenceMatcher


# Common words can make unrelated short sentences look similar.
COMMON_WORDS = set("a an the is are for to of and in on at".split())


def _words(text):
    return [word.rstrip(".,;:!?") for word in text.casefold().split()]


def _search_terms(words):
    # Standalone amounts can differ even when the surrounding wording is identical.
    return [word for word in words if word not in COMMON_WORDS and any(c.isalpha() for c in word)]


def _candidate(claim, statements):
    words = _words(claim)
    query = _search_terms(words)
    if not query:
        return None
    best = None
    best_score = 0.5
    for statement in statements:
        other = _words(statement)
        if words == other:
            # For conflicts, prefer showing the differing statement over an exact copy.
            continue
        # A verbatim heading-to-bullet passage may contain earlier list items.
        # Let the final line retrieve it, but always show the complete passage.
        choices = [other]
        if "\n" in statement:
            choices.append(_words(statement.splitlines()[-1]))
        score = max(SequenceMatcher(None, _search_terms(part), query).ratio() for part in choices)
        if score > best_score:
            best, best_score = statement, score
    return best


def _differences(candidate, claim):
    # Compare all words, including the ones ignored during retrieval.
    source, target = _words(candidate), _words(claim)
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, source, target).get_opcodes():
        before = " ".join(source[i1:i2])
        after = " ".join(target[j1:j2])
        if tag == "replace":
            yield f'Candidate "{before}" vs claim "{after}"'
        elif tag == "delete":
            yield f'Candidate only "{before}"'
        elif tag == "insert":
            yield f'Claim only "{after}"'


def format_review(statements, grounding, completeness=None):
    """Render the supplied verdicts without updating them or their evidence."""
    total = len(grounding)
    supported = sum(item["verdict"] == "SUPPORTED" for item in grounding)
    lines = [f"Claims  {total} total | {supported} supported | {total - supported} unsupported"]
    for number, item in enumerate(grounding, 1):
        claim = item["claim"]
        lines.extend([
            "", f'{number}. {item["verdict"]}  {claim}',
            f'   Evidence  {item["evidence"] or "None"}',
            f'   Reason    {item["reason"]}',
        ])
        if item["verdict"] == "UNSUPPORTED":
            candidate = _candidate(claim, statements)
            if candidate:
                lines.append(f"   Candidate (review only)  {candidate}")
                lines.extend(f"   Difference  {diff}" for diff in _differences(candidate, claim))
            else:
                lines.append("   No relevant reference found.")

    if completeness is not None:
        lines.extend(["", "Required facts"])
        for number, item in enumerate(completeness, 1):
            lines.append(f'{number}. {item["status"]}  {item["fact"]}')
            lines.append(f'   {item["reason"]}')
    return "\n".join(lines)
