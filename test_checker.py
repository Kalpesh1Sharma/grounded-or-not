import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from checker import check_grounding, check_required_facts, extract_claims
from evaluate import CASES
from review import format_review


class GroundingTests(unittest.TestCase):
    def test_examples(self):
        examples = Path(__file__).with_name("examples.json")
        for case in json.loads(examples.read_text(encoding="utf-8")):
            with self.subTest(case=case["name"]):
                results = check_grounding(case["reference"], case["answer"])
                self.assertEqual([r["verdict"] for r in results], case["expected"])

    def test_original_text_and_exact_match_precedence(self):
        reference = "Apply prior to arrival. Apply before arrival."
        answer = "APPLY  before arrival!"
        result, = check_grounding(reference, answer)
        self.assertEqual(result["claim"], answer)
        self.assertEqual(result["verdict"], "SUPPORTED")
        self.assertEqual(result["evidence"], "Apply before arrival.")
        self.assertIn("normalization", result["reason"])

    def test_paraphrases_in_both_directions(self):
        for first, second in [
            ("Pay prior to pickup.", "Pay before pickup."),
            ("Pay subsequent to pickup.", "Pay after pickup."),
            ("In the event that it rains, call.", "If it rains, call."),
        ]:
            for reference, answer in [(first, second), (second, first)]:
                with self.subTest(answer=answer):
                    result, = check_grounding(reference, answer)
                    self.assertEqual(result["verdict"], "SUPPORTED")
                    self.assertEqual(result["evidence"], reference)
                    self.assertIn("phrase", result["reason"])

    def test_negative_contractions_keep_negation(self):
        result, = check_grounding("We do not ship abroad.", "We don’t ship abroad.")
        self.assertEqual(result["verdict"], "SUPPORTED")

    def test_similar_or_unrecognized_wording_is_insufficient(self):
        for reference, answer in [
            ("Return within 30 days.", "Return within 60 days."),
            ("The fee is $3.50.", "The fee is $3.05."),
            ("The fee is $20.", "The fee is €20."),
            ("Save 10% on pickup.", "Save 10 on pickup."),
            ("You can cancel.", "You cannot cancel."),
            ("You can't cancel.", "You can cancel."),
            ("Never share your code.", "Share your code."),
            ("You may cancel.", "You must cancel."),
            ("Pay prior to pickup.", "Pay after pickup."),
            ("Shipping is free.", "Delivery costs nothing."),
            ("Returns are free.", "Returns are free and shipping is free."),
            ("Shipping is free?", "Shipping is free."),
        ]:
            with self.subTest(reference=reference, answer=answer):
                result, = check_grounding(reference, answer)
                self.assertEqual(result["verdict"], "UNSUPPORTED")
                self.assertIsNone(result["evidence"])
                self.assertIn("Insufficient evidence", result["reason"])

    def test_removed_conditions(self):
        for reference in [
            "Shipping is free only for members.",
            "Shipping is free unless the parcel is oversized.",
            "If you spend $50,\nshipping is free.",
            "If you live in the U.S. shipping is free.",
            "Shipping is free; only if the order exceeds $50.",
            "Shipping is free; this does not apply to international orders.",
            "Shipping is free. This applies only to members.",
            "For members only:\n- Returns are free.\n- Shipping is free.",
            "For members only:\n\n- Returns are free.\n- Shipping is free.",
        ]:
            with self.subTest(reference=reference):
                result, = check_grounding(reference, "Shipping is free.")
                self.assertEqual(result["verdict"], "UNSUPPORTED")

    def test_qualifying_followup_preserves_evidence(self):
        reference = "Pickup is available.\nIt is not available on Sundays."
        result, = check_grounding(reference, reference.replace("\n", " "))
        self.assertEqual(result["evidence"], reference)

    def test_compound_claims_and_decimals(self):
        answer = "Pickup is free; shipping costs $3.50. Taxes and fees apply."
        results = check_grounding("Pickup is free. Taxes and fees apply.", answer)
        self.assertEqual([r["claim"] for r in results], [
            "Pickup is free", "shipping costs $3.50.", "Taxes and fees apply."
        ])
        self.assertEqual([r["verdict"] for r in results], [
            "SUPPORTED", "UNSUPPORTED", "SUPPORTED"
        ])
        self.assertEqual(extract_claims("The rating is 4.5. Taxes apply."),
                         ["The rating is 4.5.", "Taxes apply."])

    def test_lists_and_line_wraps(self):
        self.assertEqual(extract_claims("1. Keep your receipt\n2. Call us"),
                         ["Keep your receipt", "Call us"])
        self.assertEqual(extract_claims("- Send the\n  form\n- Pay online"),
                         ["Send the\n  form", "Pay online"])

    def test_empty_inputs(self):
        self.assertEqual(check_grounding("Pay first.", " \n "), [])
        self.assertEqual(check_grounding("", ""), [])
        results = check_grounding("", "Pay first. Keep your receipt.")
        self.assertEqual([r["verdict"] for r in results], ["UNSUPPORTED"] * 2)


class ContextTests(unittest.TestCase):
    def test_restriction_is_part_of_the_rule(self):
        for restriction in ["Opened products are excluded.", "Sale items are ineligible.",
                            "Gift cards do not qualify.", "Exclusions apply to bulk orders."]:
            with self.subTest(restriction=restriction):
                rule = "Refunds are available."
                reference = rule + "\r\n" + restriction
                partial, = check_grounding(reference, rule)
                self.assertEqual(partial["verdict"], "UNSUPPORTED")
                full, = check_grounding(reference, rule + " " + restriction)
                self.assertEqual(full["evidence"], reference)
                facts = check_required_facts(reference, reference, [rule, reference])
                self.assertEqual([r["status"] for r in facts], ["UNVERIFIED_REQUIREMENT", "PRESENT"])

    def test_independent_sentences_and_boundaries(self):
        for reference in [
            "Shipping is free. Taxes are not included.",
            "Shipping is free. Pickup is only available on weekdays.",
            "Shipping is free.\n\nOpened products are excluded.",
            "- Shipping is free.\n- Opened products are excluded.",
            "Shipping is free.\n- Call first.",
        ]:
            with self.subTest(reference=reference):
                result, = check_grounding(reference, "Shipping is free.")
                self.assertEqual(result["evidence"], "Shipping is free.")

    def test_heading_and_later_bullet_use_contiguous_source(self):
        passage = "Premium members\r\n\r\n1. Free pickup.\r\n2. Returns are free."
        reference = "Bring ID.\r\n" + passage + "\r\n\r\nTerms apply."
        scoped = "Premium members:\n- Returns are free."
        full, = check_grounding(reference, scoped)
        self.assertEqual(full["evidence"], passage)
        for claim in ["Returns are free.", "Basic members\n- Returns are free."]:
            result, = check_grounding(reference, claim)
            self.assertEqual(result["verdict"], "UNSUPPORTED")
        fact, = check_required_facts(reference, scoped, [scoped])
        self.assertEqual(fact["status"], "PRESENT")
        self.assertEqual(fact["reference_evidence"], passage)
        self.assertEqual(fact["answer_evidence"], scoped)

    def test_separate_sections_and_scope_end(self):
        reference = ("Members only\n- Delivery is free.\nGuests:\n- Delivery is not free."
                     "\n\nPickup is free.")
        self.assertEqual([r["verdict"] for r in check_grounding(reference, reference)],
                         ["SUPPORTED"] * 3)
        result, = check_grounding(reference, "Guests\n- Delivery is free.")
        self.assertEqual(result["verdict"], "UNSUPPORTED")
        result, = check_grounding(reference, "Pickup is free.")
        self.assertEqual(result["evidence"], "Pickup is free.")

    def test_organizational_labels_do_not_require_scope(self):
        for heading in ["Benefits", "Information:", "## Overview"]:
            result, = check_grounding(heading + "\n- Bring ID.", "Bring ID.")
            self.assertEqual(result["evidence"], "Bring ID.")

    def test_review_preserves_scope_and_intervening_text(self):
        reference = "Members only\n- Pickup is free.\n- Returns are free."
        results = check_grounding(reference, "Returns are free.")
        report = format_review(extract_claims(reference), results)
        self.assertIn("Candidate (review only)  " + reference, report)
        self.assertIsNone(results[0]["evidence"])


class SemicolonTests(unittest.TestCase):
    def test_omitted_exclusions(self):
        for restriction in [
            "opened products are excluded",
            "final sale items are ineligible",
            "custom orders fall outside this policy",
        ]:
            with self.subTest(restriction=restriction):
                reference = f"Refunds are available within 30 days; {restriction}."
                result, = check_grounding(reference, "Refunds are available within 30 days.")
                self.assertEqual(result["verdict"], "UNSUPPORTED")
                self.assertIsNone(result["evidence"])

    def test_conditions_on_either_side(self):
        for reference in [
            "Pickup is free; a minimum spend of $50 applies.",
            "Membership is required; pickup is free.",
            "Pickup is free; provided you book ahead.",
        ]:
            with self.subTest(reference=reference):
                result, = check_grounding(reference, "Pickup is free.")
                self.assertEqual(result["verdict"], "UNSUPPORTED")

    def test_identical_statements_keep_full_evidence(self):
        for statement in [
            "Refunds are available within 30 days; opened products are excluded.",
            "Pickup is free; shipping costs $3.50.",
            "Membership is required; pickup is free.",
        ]:
            with self.subTest(statement=statement):
                result, = check_grounding(statement, statement)
                self.assertEqual(result["verdict"], "SUPPORTED")
                self.assertEqual(result["claim"], statement)
                self.assertEqual(result["evidence"], statement)

    def test_independent_policy_sentences_support_separate_answer_clauses(self):
        reference = "Pickup is free. Shipping costs $3.50."
        results = check_grounding(reference, "Pickup is free; shipping costs $3.50.")
        self.assertEqual([r["verdict"] for r in results], ["SUPPORTED", "SUPPORTED"])
        self.assertEqual([r["evidence"] for r in results],
                         ["Pickup is free.", "Shipping costs $3.50."])

    def test_standalone_clause_needs_independent_evidence(self):
        result, = check_grounding("Pickup is free; shipping costs $3.50.", "Pickup is free.")
        self.assertEqual(result["verdict"], "UNSUPPORTED")

    def test_keep_uncertain_answer_clauses_together(self):
        for answer in [
            "Pickup is free; only if you book ahead.",
            "Shipping is free; a minimum spend applies.",
        ]:
            with self.subTest(answer=answer):
                result, = check_grounding("Pickup is free.", answer)
                self.assertEqual(result["claim"], answer)
                self.assertEqual(result["verdict"], "UNSUPPORTED")


class RequiredFactTests(unittest.TestCase):
    def test_check_only_requested_facts_in_order(self):
        reference = "Pay prior to pickup. Keep the receipt. Bring ID."
        answer = "Pay before pickup. Delivery is free."
        facts = ["Pay before pickup.", "Keep the receipt.", "Delivery is free."]
        results = check_required_facts(reference, answer, facts)
        self.assertEqual([r["fact"] for r in results], facts)
        self.assertEqual([r["status"] for r in results],
                         ["PRESENT", "NOT_FOUND", "UNVERIFIED_REQUIREMENT"])
        self.assertEqual(results[0]["reference_evidence"], "Pay prior to pickup.")
        self.assertEqual(results[0]["answer_evidence"], "Pay before pickup.")
        self.assertIsNone(results[1]["answer_evidence"])
        self.assertIsNone(results[2]["reference_evidence"])

    def test_empty_inputs(self):
        fact = "Keep the receipt."
        self.assertEqual(check_required_facts(fact, fact, []), [])
        missing, = check_required_facts(fact, "", [fact])
        self.assertEqual(missing["status"], "NOT_FOUND")
        unknown, = check_required_facts("", fact, [fact])
        self.assertEqual(unknown["status"], "UNVERIFIED_REQUIREMENT")

    def test_unrecognized_paraphrase_can_be_missed(self):
        fact = "Shipping is free."
        result, = check_required_facts(fact, "Delivery costs nothing.", [fact])
        self.assertEqual(result["status"], "NOT_FOUND")
        self.assertIn("paraphrase", result["reason"])

    def test_check_full_requirement_against_policy(self):
        fact = "Returns are free."
        result, = check_required_facts("Returns are free; membership is required.", fact, [fact])
        self.assertEqual(result["status"], "UNVERIFIED_REQUIREMENT")

    def test_answer_uses_grounding_boundaries_and_equivalences(self):
        reference = "Pay before pickup. Bring ID."
        results = check_required_facts(reference, "Pay prior to pickup; bring ID.",
                                       ["Pay before pickup.", "Bring ID."])
        self.assertEqual([r["status"] for r in results], ["PRESENT", "PRESENT"])


class ConflictTests(unittest.TestCase):
    def test_conflict_blocks_both_directions(self):
        for reference in [
            "Shipping is free. Shipping is not free.",
            "Shipping isn't free. Shipping is free.",
        ]:
            for claim in ["Shipping is free.", "Shipping is not free."]:
                with self.subTest(reference=reference, claim=claim):
                    result, = check_grounding(reference, claim)
                    self.assertEqual(result["verdict"], "UNSUPPORTED")
                    self.assertIsNone(result["evidence"])
                    self.assertIn("Conflicting", result["reason"])

    def test_conflict_is_local_to_matching_statements(self):
        reference = "Returns are accepted. Returns aren't accepted. Postage is free."
        results = check_grounding(reference, "Returns are accepted. Postage is free.")
        self.assertEqual([r["verdict"] for r in results], ["UNSUPPORTED", "SUPPORTED"])

    def test_different_scopes_and_explicit_negative(self):
        reference = "Delivery is free. Pickup is not free. Delivery is not free abroad."
        results = check_grounding(reference, "Delivery is free. Pickup is not free.")
        self.assertEqual([r["verdict"] for r in results], ["SUPPORTED", "SUPPORTED"])

    def test_required_fact_conflicts(self):
        fact = "Shipping is free."
        conflict = "Shipping is free. Shipping is not free."
        unverified, = check_required_facts(conflict, fact, [fact])
        self.assertEqual(unverified["status"], "UNVERIFIED_REQUIREMENT")
        ambiguous, = check_required_facts(fact, conflict, [fact])
        self.assertEqual(ambiguous["status"], "NOT_FOUND")


class NumericConflictTests(unittest.TestCase):
    def test_competing_fixed_values_block_all_versions(self):
        for reference in [
            "The fee is $5. The fee is $10. The fee is $5.00.",
            "Delivery costs €2.75. Delivery costs €2.95.",
            "Refunds take 5 business days. Refunds take 7 business days.",
            "Processing takes 3 hours. Processing takes 4 hours.",
            "The return window is 14 days. The return window is 30 days.",
        ]:
            with self.subTest(reference=reference):
                results = check_grounding(reference, reference)
                self.assertGreaterEqual(len(results), 2)
                for result in results:
                    self.assertEqual(result["verdict"], "UNSUPPORTED")
                    self.assertIn("Conflicting fixed values", result["reason"])
                    self.assertIsNone(result["evidence"])

    def test_different_attributes_and_units_are_independent(self):
        for reference in [
            "The fee is $5. The fee is $5.00.",
            "Delivery costs $5. Delivery costs €10.",
            "Shipping costs $5. Pickup costs $10.",
            "Refunds take 5 days. Refunds take 7 business days.",
            "Shipping takes 5 hours. Shipping takes 2 days.",
            "The fee is $5 for members. The fee is $10 for guests.",
            "The fee is $5 before pickup. The fee is $10 after pickup.",
        ]:
            with self.subTest(reference=reference):
                results = check_grounding(reference, reference)
                self.assertEqual([r["verdict"] for r in results], ["SUPPORTED"] * 2)

    def test_uncertain_or_bounded_values_are_skipped(self):
        for template in [
            "Delivery takes 1-{n} days.", "Delivery takes up to {n} days.",
            "Ship within {n} days.", "The deadline is {n} days.",
            "Refunds typically take {n} days.", "Refunds can take {n} days.",
            "The estimated fee is ${n}.", "Delivery costs about ${n}.",
            "The minimum fee is ${n}.", "The fee is ${n} if you pay online.",
        ]:
            with self.subTest(template=template):
                reference = template.format(n=3) + " " + template.format(n=5)
                results = check_grounding(reference, reference)
                self.assertEqual([r["verdict"] for r in results], ["SUPPORTED"] * 2)

    def test_conflict_stays_inside_one_heading(self):
        reference = "Guests\n- The fee is $5.\n- The fee is $7.\nMembers:\n- The fee is $10."
        results = check_grounding(reference, reference)
        self.assertEqual([r["verdict"] for r in results],
                         ["UNSUPPORTED", "UNSUPPORTED", "SUPPORTED"])
        self.assertEqual(results[-1]["evidence"], "Members:\n- The fee is $10.")

    def test_estimate_heading_does_not_establish_fixed_values(self):
        reference = "Estimated fees\n- Delivery costs £10.\n- Delivery costs £12."
        results = check_grounding(reference, reference)
        self.assertEqual([r["verdict"] for r in results], ["SUPPORTED", "SUPPORTED"])

    def test_conflicting_amounts_affect_completeness_and_review(self):
        fact = "The fee is $5."
        conflict = "The fee is $5. The fee is $10."
        unverified, = check_required_facts(conflict, fact, [fact])
        self.assertEqual(unverified["status"], "UNVERIFIED_REQUIREMENT")
        ambiguous, = check_required_facts(fact, conflict, [fact])
        self.assertEqual(ambiguous["status"], "NOT_FOUND")
        review = format_review(extract_claims(conflict), check_grounding(conflict, fact))
        self.assertIn("Conflicting fixed values", review)
        self.assertIn("Candidate (review only)  The fee is $10.", review)
        self.assertIn("Evidence  None", review)


class ReviewTests(unittest.TestCase):
    def test_review_preserves_all_nine_grounding_results(self):
        for reference, answer, _ in CASES:
            with self.subTest(answer=answer):
                results = check_grounding(reference, answer)
                original = [item.copy() for item in results]
                report = format_review(extract_claims(reference), results)
                self.assertEqual(results, original)
                for number, item in enumerate(original, 1):
                    self.assertIn(f'{number}. {item["verdict"]}  {item["claim"]}', report)

    def test_differences_are_textual_and_never_evidence(self):
        for reference, answer, difference in [
            ("Return within 30 days.", "Return within 60 days.", '"30" vs claim "60"'),
            ("The fee is $3.50.", "The fee is $3.05.", '"$3.50" vs claim "$3.05"'),
            ("Postage is not refundable.", "Postage is refundable.", 'Candidate only "not"'),
            ("You can cancel.", "You cannot cancel.", '"can" vs claim "cannot"'),
            ("Pay before pickup.", "Pay after pickup.", '"before" vs claim "after"'),
            ("Refunds take 7 business days.", "Refunds take 7 days.", 'Candidate only "business"'),
            ("Returns are free for members.", "Returns are free.", 'Candidate only "for members"'),
        ]:
            with self.subTest(answer=answer):
                results = check_grounding(reference, answer)
                report = format_review(extract_claims(reference), results)
                self.assertIn("1. UNSUPPORTED", report)
                self.assertIn("Evidence  None", report)
                self.assertIn(f"Candidate (review only)  {reference}", report)
                self.assertIn(difference, report)
                self.assertIsNone(results[0]["evidence"])

    def test_no_relevant_reference(self):
        for reference, answer in [
            ("Shipping is free.", "Delivery costs nothing."),
            ("Shipping is free.", "Parking is free."),
            ("Returns take 7 days.", "The museum opens at noon."),
            ("", "Bring ID."),
        ]:
            with self.subTest(answer=answer):
                results = check_grounding(reference, answer)
                report = format_review(extract_claims(reference), results)
                self.assertIn("1. UNSUPPORTED", report)
                self.assertIn("No relevant reference found.", report)
                self.assertNotIn("Candidate", report)

    def test_conflict_shows_differing_statement(self):
        reference = "Shipping is free. Shipping is not free."
        results = check_grounding(reference, "Shipping is free.")
        report = format_review(extract_claims(reference), results)
        self.assertIn("Conflicting statements", report)
        self.assertIn("Candidate (review only)  Shipping is not free.", report)
        self.assertIn("Evidence  None", report)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        script = Path(__file__).with_name("checker.py")
        return subprocess.run(
            [sys.executable, script, *args], capture_output=True, text=True
        )

    def text_file(self, text, encoding):
        # Close the file before opening it from a second process on Windows.
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", encoding=encoding, delete=False
        ) as file:
            path = Path(file.name)
            self.addCleanup(path.unlink)
            file.write(text)
        return path

    def test_text_file_and_mixed_inputs(self):
        reference = "Pay €5 prior to entry."
        answer = "Pay €5 before entry."
        expected = check_grounding(reference, answer)
        policy = self.text_file(reference, "utf-8-sig")
        reply = self.text_file(answer, "utf-8")
        for args in [
            ("--reference", reference, "--answer", answer),
            ("--reference-file", policy, "--answer-file", reply),
            ("--reference", reference, "--answer-file", reply),
            ("--reference-file", policy, "--answer", answer),
        ]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_file_evidence_retains_original_lines(self):
        policy = self.text_file("Members only\n- Keep the receipt.\n- Pickup is free.", "utf-8")
        result = self.run_cli("--reference-file", policy, "--answer", "Members only:\n- Pickup is free.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)[0]["evidence"], policy.read_bytes().decode("utf-8"))

    def test_invalid_inputs_report_cli_errors(self):
        for args in [
            ("--answer", "Pay now."),
            ("--reference", "Text", "--reference-file", "policy.txt", "--answer", "Text"),
            ("--reference-file", "missing/policy.txt", "--answer", "Text"),
        ]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_required_facts_are_opt_in_and_repeatable(self):
        args = ("--reference", "Pay now. Keep the receipt.", "--answer", "Pay now.")
        original = self.run_cli(*args)
        self.assertEqual(original.returncode, 0, original.stderr)
        grounding = json.loads(original.stdout)
        self.assertIsInstance(grounding, list)
        result = self.run_cli(*args, "--required-fact", "Pay now.",
                              "--required-fact", "Keep the receipt.")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["grounding"], grounding)
        self.assertEqual([r["status"] for r in output["completeness"]], ["PRESENT", "NOT_FOUND"])

    def test_review_and_json_use_the_same_results(self):
        args = ("--reference", "Pay before pickup. Bring ID.",
                "--answer", "Bring ID. Pay after pickup.",
                "--required-fact", "Bring ID.", "--required-fact", "Pay before pickup.",
                "--required-fact", "Delivery is free.")
        default = self.run_cli(*args)
        explicit = self.run_cli(*args, "--format", "json")
        review = self.run_cli(*args, "--format", "review")
        self.assertEqual(review.returncode, 0, review.stderr)
        self.assertEqual(default.stdout, explicit.stdout)
        output = json.loads(default.stdout)
        self.assertIn("2 total | 1 supported | 1 unsupported", review.stdout)
        self.assertIn("Evidence  Bring ID.", review.stdout)
        self.assertEqual(review.stdout.count("Candidate (review only)"), 1)
        for item in output["grounding"]:
            self.assertEqual(set(item), {"claim", "verdict", "evidence", "reason"})
            self.assertIn(f'{item["verdict"]}  {item["claim"]}', review.stdout)
        for item in output["completeness"]:
            self.assertIn(f'{item["status"]}  {item["fact"]}', review.stdout)

    def test_review_examples(self):
        result = self.run_cli("--format", "review")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count(" total | "), 5)


if __name__ == "__main__":
    unittest.main()
