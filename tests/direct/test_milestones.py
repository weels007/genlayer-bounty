"""The reading: one bit per milestone, and only the proved ones are paid.

No milestone is paid on a claim: the contract reads its own page, and a quote the
page does not contain proves nothing. A milestone that is not proved simply stays
unpaid — the committee can prove that a page shows the work and it cannot prove
that a page does not — and after three attestations the donor may reclaim it.
"""

import json

import pytest

TITLE = "Ship the first public release"
PAGE_ONE = "https://work.example.com/one"
PAGE_TWO = "https://work.example.com/two"
UNGROUNDABLE = "https://work.example.com/ungroundable"
EMPTY = "https://work.example.com/empty"

CRITERION_ONE = "The page says the project shipped milestone one."
CRITERION_TWO = "The page says the project shipped milestone two."

ONE_PAGE = (
    "The project shipped milestone one on the first of March. The release notes "
    "for version 1.0 are published, and the changelog lists every fix."
)
TWO_PAGE = (
    "The project shipped milestone two in April. Its changelog lists every fix "
    "that went into the release."
)
ONE_QUOTE = "The project shipped milestone one on the first of March."
TWO_QUOTE = "The project shipped milestone two in April."

BUDGET = 1000
ATTEMPTS = 3


def _deployed(direct_deploy):
    return direct_deploy("contracts/Bounty.py")


def _mock_pages(direct_vm, second=TWO_PAGE):
    direct_vm.mock_web(
        r".*work\.example\.com/one.*", {"status": 200, "body": ONE_PAGE}
    )
    direct_vm.mock_web(
        r".*work\.example\.com/two.*", {"status": 200, "body": second}
    )
    direct_vm.mock_web(
        r".*work\.example\.com/ungroundable.*", {"status": 200, "body": "ok."}
    )
    direct_vm.mock_web(r".*work\.example\.com/empty.*", {"status": 200, "body": ""})


def _mock_answer(direct_vm, fragment, answer, quote):
    direct_vm.mock_llm(
        r"(?s).*\[\[BOUNTY_READING\]\].*" + fragment + r".*",
        json.dumps({"answer": answer, "quote": quote, "reason": "the page says so"}),
    )


def _mock_both(direct_vm, first=("PROVEN", ONE_QUOTE), second=("PROVEN", TWO_QUOTE)):
    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/one", first[0], first[1])
    _mock_answer(direct_vm, r"work\.example\.com/two", second[0], second[1])


def _opened(
    direct_vm,
    contract,
    donor,
    worker,
    pages=None,
    criteria=None,
    weights=None,
    value=BUDGET,
):
    direct_vm.sender = donor
    direct_vm.value = value
    bounty_id = contract.open_bounty(
        TITLE,
        list(pages or [PAGE_ONE, PAGE_TWO]),
        list(criteria or [CRITERION_ONE, CRITERION_TWO]),
        list(weights or [6000, 4000]),
        worker,
        "ref-1",
    )
    direct_vm.value = 0
    return bounty_id


def _attested(direct_vm, contract, caller, bounty_id):
    direct_vm.sender = caller
    return contract.attest(bounty_id)


def test_both_proved_pays_the_whole_budget(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_both(direct_vm)
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "11"

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "DONE"
    assert record["released"] == "11"
    assert record["released_total"] == BUDGET
    assert record["attempts"] == 1

    assert contract.get_summary()["milestones_released"] == 2
    assert contract.get_summary()["completed"] == 1

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0
    assert ledger["total_in"] == ledger["total_out"] + ledger["locked_total"]


def test_a_partial_read_pays_only_the_proved(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_both(direct_vm, second=("SILENT", ""))
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "10"

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "OPEN"
    assert record["released"] == "10"
    # 1000 × 6000 ÷ 10000: the share of the milestone that was proved.
    assert record["released_total"] == 600
    assert record["attempts"] == 1

    ledger = contract.get_ledger()
    assert ledger["total_out"] == 600
    assert ledger["locked_total"] == 400


def test_a_proven_milestone_is_never_read_again(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_both(direct_vm, second=("SILENT", ""))
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "10"

    # The second read only fetches the milestone that is still unpaid: the mock for
    # the first page is gone and nothing needs it.
    direct_vm.clear_mocks()
    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/two", "PROVEN", TWO_QUOTE)
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "11"

    assert contract.get_bounty(bounty_id)["released_total"] == BUDGET
    assert contract.get_bounty(bounty_id)["status"] == "DONE"


def test_an_ungrounded_quote_proves_nothing(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[UNGROUNDABLE],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    _mock_answer(
        direct_vm,
        r"work\.example\.com/ungroundable",
        "PROVEN",
        "the sentence the page does not contain at all",
    )
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "0"

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "OPEN"
    assert record["released_total"] == 0
    assert record["attempts"] == 1

    ledger = contract.get_ledger()
    assert ledger["total_out"] == 0
    assert ledger["locked_total"] == BUDGET


def test_an_unreadable_answer_proves_nothing(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[PAGE_ONE],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/one", "UNDECIDED", "")
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "0"

    direct_vm.clear_mocks()
    _mock_pages(direct_vm)
    _mock_answer(
        direct_vm, r"work\.example\.com/one", "NOT PROVEN", ONE_QUOTE
    )
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "0"

    assert contract.get_bounty(bounty_id)["attempts"] == 2


def test_the_last_milestone_carries_the_dust(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        weights=[5000, 5000],
        value=1001,
    )

    _mock_both(direct_vm)
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "11"

    # 1001 × 5000 ÷ 10000 is 500 for each half, and the last milestone takes
    # the remaining wei, so no budget is stranded in a finished bounty.
    record = contract.get_bounty(bounty_id)
    assert record["released_total"] == 1001
    assert contract.get_ledger()["locked_total"] == 0


def test_three_attempts_then_the_donor_reclaims(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[UNGROUNDABLE],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/ungroundable", "SILENT", "")
    for _ in range(ATTEMPTS):
        assert _attested(direct_vm, contract, direct_owner, bounty_id) == "0"

    assert contract.get_bounty(bounty_id)["attempts"] == ATTEMPTS

    direct_vm.sender = direct_alice
    contract.reclaim(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 0
    assert contract.get_summary()["reclaimed"] == 1

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0

    # Nothing is left to reclaim a second time.
    with direct_vm.expect_revert("[EXPECTED]:bounty_closed"):
        contract.reclaim(bounty_id)


def test_an_empty_page_is_external(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[EMPTY],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXTERNAL]:empty_page"):
        contract.attest(bounty_id)

    # The attempt was rolled back with the revert, and nothing moved.
    assert contract.get_bounty(bounty_id)["attempts"] == 0
    assert contract.get_ledger()["locked_total"] == BUDGET


def test_the_attempts_are_finite(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[UNGROUNDABLE],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/ungroundable", "SILENT", "")
    for _ in range(ATTEMPTS):
        _attested(direct_vm, contract, direct_owner, bounty_id)

    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXPECTED]:too_many_attempts"):
        contract.attest(bounty_id)


def test_a_done_bounty_is_not_read_again(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(
        direct_vm,
        contract,
        direct_alice,
        direct_bob,
        pages=[PAGE_ONE],
        criteria=[CRITERION_ONE],
        weights=[10000],
    )

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/one", "PROVEN", ONE_QUOTE)
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "1"

    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXPECTED]:bounty_closed"):
        contract.attest(bounty_id)


def test_the_reading_reports_the_bits_and_the_quotes(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_both(direct_vm, second=("SILENT", ""))
    _attested(direct_vm, contract, direct_owner, bounty_id)

    reading = contract.get_milestones(bounty_id)
    assert reading["bits"] == "10"
    assert reading["attempts"] == 1

    milestones = reading["milestones"]
    assert len(milestones) == 2
    assert milestones[0]["released"] is True
    assert milestones[0]["quote"] == ONE_QUOTE
    assert len(milestones[0]["digest"]) == 64
    assert milestones[0]["share"] == 600
    assert milestones[1]["released"] is False
    assert milestones[1]["quote"] == ""
    assert milestones[1]["share"] == 400

    # The reading is behind its own view: a listing of bounties stays small.
    assert "quotes" not in contract.get_bounty(bounty_id)


def test_an_unknown_bounty_is_never_read(direct_deploy):
    contract = _deployed(direct_deploy)

    with pytest.raises(Exception):
        contract.attest("bo-404")
    with pytest.raises(Exception):
        contract.get_milestones("bo-404")



def test_a_page_that_never_reads_again_lets_the_donor_reclaim(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    """Every later attestation failing books no attempt, so reclaim needs the clock.

    An attestation that cannot fetch its page rolls back with the attempt, so
    `MAX_ATTEMPTS` is never reached and the rest of the budget would stay
    locked. The new path is bounded by the clock instead.
    """
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/one", "SILENT", "")
    _mock_answer(direct_vm, r"work\.example\.com/two", "SILENT", "")
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "00"

    assert contract.get_bounty(bounty_id)["attempts"] == 1

    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("[EXPECTED]:not_reclaimable"):
        contract.reclaim(bounty_id)

    direct_vm.warp("2025-01-04T00:00:00Z")
    contract.reclaim(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 0

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0
    assert ledger["total_in"] == ledger["total_out"] + ledger["locked_total"]


def test_a_reclaim_after_a_stall_keeps_the_shares_already_paid(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_pages(direct_vm)
    _mock_answer(direct_vm, r"work\.example\.com/one", "PROVEN", ONE_QUOTE)
    _mock_answer(direct_vm, r"work\.example\.com/two", "SILENT", "")
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "10"

    record = contract.get_bounty(bounty_id)
    assert record["released_total"] == 600, "1000 × 6000 ÷ 10000"

    direct_vm.warp("2025-01-04T00:00:00Z")
    direct_vm.sender = direct_alice
    contract.reclaim(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 600, "a share that was proved stays paid"

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0
    assert ledger["total_in"] == ledger["total_out"] + ledger["locked_total"]



def test_a_later_attestation_that_fails_still_lets_the_donor_reclaim(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    """After the first attestation, a page that goes empty makes the next read fail.

    That failure reverts, so no attempt is booked: the attempts stay at one and
    `reclaim` would need three. The clock is the exit, and the share that was
    already proved stays paid and stays on the ledger.
    """
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    _mock_both(direct_vm, second=("SILENT", ""))
    assert _attested(direct_vm, contract, direct_owner, bounty_id) == "10"

    record = contract.get_bounty(bounty_id)
    assert record["attempts"] == 1
    assert record["released_total"] == 600

    direct_vm.clear_mocks()
    direct_vm.mock_web(r".*work\.example\.com.*", {"status": 200, "body": ""})

    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXTERNAL]:empty_page"):
        contract.attest(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "OPEN"
    assert record["attempts"] == 1, "a read that failed must book no attempt"
    assert record["released_total"] == 600

    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("[EXPECTED]:not_reclaimable"):
        contract.reclaim(bounty_id)

    direct_vm.warp("2025-01-04T00:00:00Z")
    contract.reclaim(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 600, "a share that was proved stays paid"

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0
    assert ledger["total_in"] == ledger["total_out"] + ledger["locked_total"]
