"""Compare the current checker with nine human labels, including known misses."""

from checker import check_grounding


# Each label applies to the complete answer. Case 9 includes an unsupported bonus.
CASES = [
    ("Refunds take 7 business days.", "Refunds take 7 days.", "UNSUPPORTED"),
    ("Customers may request a refund.", "Customers will receive a refund.", "UNSUPPORTED"),
    ("The seller pays the buyer $15.", "The buyer pays the seller $15.", "UNSUPPORTED"),
    ("Returns are free for premium members.", "Returns are free.", "UNSUPPORTED"),
    (
        "Refunds are available within 30 days; opened products are excluded.",
        "Refunds are available within 30 days.",
        "UNSUPPORTED",
    ),
    (
        "Customers cannot cancel dispatched orders.",
        "Customers can cancel dispatched orders.",
        "UNSUPPORTED",
    ),
    ("Payment is required prior to pickup.", "Payment is required before pickup.", "SUPPORTED"),
    ("Shipping is free.", "Delivery costs nothing.", "SUPPORTED"),
    ("Refunds take 5 days.", "Refunds take 5 days and include a $10 bonus.", "UNSUPPORTED"),
]


def main():
    correct = 0
    for number, (reference, answer, expected) in enumerate(CASES, 1):
        results = check_grounding(reference, answer)
        actual = [result["verdict"] for result in results]
        matched = actual == [expected]
        correct += matched
        note = "" if matched else " (mismatch)"
        print(f"{number}. Expected {expected}, got {', '.join(actual)}{note}")
    print(f"{correct}/{len(CASES)} matched the human labels.")


if __name__ == "__main__":
    main()
