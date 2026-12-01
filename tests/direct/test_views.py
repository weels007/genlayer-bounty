"""Views: what the register admits about itself, and what a reader can check."""

import json

TITLE = "Ship the first public release"
PAGE_ONE = "https://work.example.com/one"
PAGE_TWO = "https://work.example.com/two"
CRITERION_ONE = "The page says the project shipped milestone one."
CRITERION_TWO = "The page says the project shipped milestone two."

ONE_PAGE = (
    "The project shipped milestone one on the first of March. The release notes "
    "for version 1.0 are published, and the changelog lists every fix."
)
ONE_QUOTE = "The project shipped milestone one on the first of March."

BUDGET = 1000


def _deployed(direct_deploy):
    return direct_deploy("contracts/Bounty.py")


def _opened(direct_vm, contract, donor, worker, ref="ref-1", value=BUDGET):
    direct_vm.sender = donor
    direct_vm.value = value
    bounty_id = contract.open_bounty(
        TITLE,
        [PAGE_ONE, PAGE_TWO],
        [CRITERION_ONE, CRITERION_TWO],
        [6000, 4000],
        worker,
        ref,
    )
    direct_vm.value = 0
    return bounty_id


def _mock_reading(direct_vm):
    direct_vm.mock_web(r".*work\.example\.com/one.*", {"status": 200, "body": ONE_PAGE})
    direct_vm.mock_web(
        r".*work\.example\.com/two.*",
        {"status": 200, "body": "Nothing has been shipped yet."},
    )
    direct_vm.mock_llm(
        r"(?s).*\[\[BOUNTY_READING\]\].*work\.example\.com/one.*",
        json.dumps({"answer": "PROVEN", "quote": ONE_QUOTE, "reason": "it says so"}),
    )
    direct_vm.mock_llm(
        r"(?s).*\[\[BOUNTY_READING\]\].*work\.example\.com/two.*",
        json.dumps({"answer": "SILENT", "quote": "", "reason": "it does not say"}),
    )


def test_a_fresh_register_is_empty(direct_deploy):
    contract = _deployed(direct_deploy)

    assert contract.get_bounty_ids()["ids"] == []
    assert contract.get_bounties() == {}
    assert contract.get_ledger() == {"total_in": 0, "total_out": 0, "locked_total": 0}

    summary = contract.get_summary()
    assert summary["bounties"] == 0
    assert summary["completed"] == 0
    assert summary["reclaimed"] == 0


def test_bounties_are_listed_in_order(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)

    _opened(direct_vm, contract, direct_alice, direct_bob, ref="a")
    _opened(direct_vm, contract, direct_owner, direct_bob, ref="b")

    assert contract.get_bounty_ids()["ids"] == ["bo-1", "bo-2"]

    bounties = contract.get_bounties()
    assert len(bounties) == 2
    assert bounties["bo-1"]["status"] == "OPEN"
    assert bounties["bo-1"]["pages"] == [PAGE_ONE, PAGE_TWO]
    assert bounties["bo-1"]["weights"] == [6000, 4000]


def test_the_milestones_report_the_bits_and_the_quotes(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_reading(direct_vm)
    direct_vm.sender = direct_owner
    contract.attest(bounty_id)

    reading = contract.get_milestones(bounty_id)
    assert reading["bits"] == "10"
    assert reading["attempts"] == 1
    assert reading["reason"] == "it says so it does not say"

    milestones = reading["milestones"]
    assert [milestone["released"] for milestone in milestones] == [True, False]
    assert milestones[0]["quote"] == ONE_QUOTE
    assert len(milestones[0]["digest"]) == 64
    assert milestones[1]["digest"] != ""
    assert milestones[1]["criterion"] == CRITERION_TWO


def test_unknown_bounties_have_no_milestones(direct_deploy, direct_alice):
    contract = _deployed(direct_deploy)

    assert contract.get_credit(direct_alice) == 0
    assert contract.get_balance() == 0


def test_the_rules_are_public(direct_deploy):
    contract = _deployed(direct_deploy)
    rules = contract.get_rules()

    assert rules["min_budget"] == 200
    assert rules["max_budget"] == 20000
    assert rules["min_milestones"] == 1
    assert rules["max_milestones"] == 4
    assert rules["total_bps"] == 10000
    assert rules["min_weight_bps"] == 500
    assert rules["min_quote_chars"] == 20
    assert rules["max_attempts"] == 3
    assert set(rules["answers"]) == {"PROVEN"}
    assert rules["statuses"] == ["OPEN", "DONE", "CLOSED"]
