"""Opening a bounty: the budget, the milestones, the worker, and the exits.

A bounty starts with one title, a frozen list of milestones, a worker and a split
of the budget. Every refusal on a payable call is a credit, never a revert,
because the money was already attached when the call arrived.
"""

import pytest

TITLE = "Ship the first public release"
PAGE_ONE = "https://work.example.com/one"
PAGE_TWO = "https://work.example.com/two"
CRITERION_ONE = "The page says the project shipped milestone one."
CRITERION_TWO = "The page says the project shipped milestone two."

BUDGET = 1000


def _deployed(direct_deploy):
    return direct_deploy("contracts/Bounty.py")


def _opened(
    direct_vm,
    contract,
    donor,
    worker,
    ref="ref-1",
    value=BUDGET,
    pages=None,
    criteria=None,
    weights=None,
    title=TITLE,
):
    direct_vm.sender = donor
    direct_vm.value = value
    result = contract.open_bounty(
        title,
        list(pages or [PAGE_ONE, PAGE_TWO]),
        list(criteria or [CRITERION_ONE, CRITERION_TWO]),
        list(weights or [6000, 4000]),
        worker,
        ref,
    )
    direct_vm.value = 0
    return result


def test_a_bounty_locks_the_budget(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.warp("2025-01-01T00:00:00Z")
    contract = _deployed(direct_deploy)

    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    assert bounty_id == "bo-1"

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "OPEN"
    assert record["title"] == TITLE
    assert record["pages"] == [PAGE_ONE, PAGE_TWO]
    assert record["weights"] == [6000, 4000]
    assert record["budget"] == BUDGET
    assert record["released"] == "00"
    assert record["released_total"] == 0
    assert record["attempts"] == 0
    assert record["worker"] == "0x" + bytes(direct_bob).hex()

    assert contract.get_ledger() == {
        "total_in": BUDGET,
        "total_out": 0,
        "locked_total": BUDGET,
    }
    assert contract.get_summary()["bounties"] == 1


def test_a_zero_budget_is_a_plain_revert(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = _deployed(direct_deploy)

    direct_vm.sender = direct_alice
    direct_vm.value = 0
    with direct_vm.expect_revert("[EXPECTED]:zero_budget"):
        contract.open_bounty(
            TITLE,
            [PAGE_ONE, PAGE_TWO],
            [CRITERION_ONE, CRITERION_TWO],
            [6000, 4000],
            direct_bob,
            "ref-1",
        )

    assert contract.get_bounty_ids()["ids"] == []


def test_a_refused_bounty_becomes_a_credit(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = _deployed(direct_deploy)

    assert _opened(direct_vm, contract, direct_alice, direct_bob, value=199) == "credit"
    assert _opened(direct_vm, contract, direct_alice, direct_bob, value=20001) == "credit"
    assert _opened(direct_vm, contract, direct_alice, direct_bob, title="soon") == "credit"
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            pages=[PAGE_ONE],
            criteria=[CRITERION_ONE],
            weights=[5000],
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            pages=[
                PAGE_ONE,
                PAGE_TWO,
                "https://work.example.com/three",
                "https://work.example.com/four",
                "https://work.example.com/five",
            ],
            criteria=[
                CRITERION_ONE,
                CRITERION_TWO,
                CRITERION_ONE,
                CRITERION_TWO,
                CRITERION_ONE,
            ],
            weights=[2000, 2000, 2000, 2000, 2000],
            ref="ref-count",
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            weights=[6000, 3000],
            ref="ref-sum",
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            weights=[9500, 100],
            ref="ref-small",
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            pages=[PAGE_ONE, PAGE_ONE],
            weights=[5000, 5000],
            ref="ref-dupe",
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            pages=["http://work.example.com/one", PAGE_TWO],
            ref="ref-http",
        )
        == "credit"
    )
    assert (
        _opened(
            direct_vm,
            contract,
            direct_alice,
            direct_bob,
            criteria=["too short", CRITERION_TWO],
            ref="ref-criterion",
        )
        == "credit"
    )
    # A worker is never the donor: the donor cannot pay itself out of its own
    # budget, which would be a bounty that proves nothing and moves everything.
    assert (
        _opened(direct_vm, contract, direct_alice, direct_alice, ref="ref-self") == "credit"
    )

    assert contract.get_bounty_ids()["ids"] == []

    # One below the floor, one above the cap, and nine refusals of a whole
    # budget: every one of them is money the sender still owns.
    credit = contract.get_credit(direct_alice)
    assert credit == 199 + 20001 + 9 * BUDGET
    assert credit == 29200

    ledger = contract.get_ledger()
    assert ledger["total_in"] == 29200
    assert ledger["locked_total"] == 29200
    assert ledger["total_out"] == 0

    direct_vm.sender = direct_alice
    contract.withdraw_credit()

    assert contract.get_credit(direct_alice) == 0
    ledger = contract.get_ledger()
    assert ledger["total_out"] == credit
    assert ledger["total_in"] == ledger["total_out"] + ledger["locked_total"]


def test_a_bounty_nobody_read_is_cancelled(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    direct_vm.sender = direct_alice
    contract.cancel(bounty_id)

    record = contract.get_bounty(bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 0
    assert contract.get_summary()["cancelled"] == 1

    ledger = contract.get_ledger()
    assert ledger["total_out"] == BUDGET
    assert ledger["locked_total"] == 0

    with direct_vm.expect_revert("[EXPECTED]:bounty_closed"):
        contract.cancel(bounty_id)


def test_only_the_donor_cancels(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXPECTED]:not_donor"):
        contract.cancel(bounty_id)

    assert contract.get_bounty(bounty_id)["status"] == "OPEN"


def test_a_reclaim_needs_the_attempts(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)
    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob)

    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("[EXPECTED]:not_reclaimable"):
        contract.reclaim(bounty_id)

    direct_vm.sender = direct_owner
    with direct_vm.expect_revert("[EXPECTED]:not_donor"):
        contract.reclaim(bounty_id)

    assert contract.get_bounty(bounty_id)["status"] == "OPEN"
    assert contract.get_ledger()["locked_total"] == BUDGET


def test_a_duplicate_reference_opens_one_bounty(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract = _deployed(direct_deploy)

    bounty_id = _opened(direct_vm, contract, direct_alice, direct_bob, ref="same")
    assert bounty_id == "bo-1"

    assert (
        _opened(direct_vm, contract, direct_alice, direct_bob, ref="same") == "credit"
    )

    # The same reference from another account is a different reference.
    assert _opened(direct_vm, contract, direct_owner, direct_bob, ref="same") == "bo-2"

    assert contract.get_bounty_ids()["ids"] == ["bo-1", "bo-2"]


def test_a_worker_with_no_address_is_a_credit(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = _deployed(direct_deploy)

    assert (
        _opened(direct_vm, contract, direct_alice, "0x" + "0" * 40, ref="ref-zero")
        == "credit"
    )

    assert contract.get_bounty_ids()["ids"] == []
    assert contract.get_credit(direct_alice) == BUDGET
