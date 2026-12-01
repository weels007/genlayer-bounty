"""Consensus: the bit string is the whole decision.

A share is paid from the bits, never from prose. The quotes are stored for a
reader and no later call reads them as a decision, so two validators that read the
same pages must produce the same bits, and a validator that cannot read a page
refuses rather than guessing.
"""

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
TWO_PAGE = (
    "The project shipped milestone two in April. Its changelog lists every fix "
    "that went into the release."
)
ONE_QUOTE = "The project shipped milestone one on the first of March."
TWO_QUOTE = "The project shipped milestone two in April."

BUDGET = 1000


def _deployed(direct_deploy):
    return direct_deploy("contracts/Bounty.py")


def _mock_pages(direct_vm):
    direct_vm.mock_web(r".*work\.example\.com/one.*", {"status": 200, "body": ONE_PAGE})
    direct_vm.mock_web(r".*work\.example\.com/two.*", {"status": 200, "body": TWO_PAGE})


def _mock_answers(direct_vm, second="PROVEN"):
    direct_vm.mock_llm(
        r"(?s).*\[\[BOUNTY_READING\]\].*work\.example\.com/one.*",
        json.dumps({"answer": "PROVEN", "quote": ONE_QUOTE, "reason": "it says so"}),
    )
    direct_vm.mock_llm(
        r"(?s).*\[\[BOUNTY_READING\]\].*work\.example\.com/two.*",
        json.dumps(
            {
                "answer": second,
                "quote": TWO_QUOTE if second == "PROVEN" else "",
                "reason": "it says so",
            }
        ),
    )


def _read(direct_vm, direct_deploy, donor, worker, caller):
    contract = _deployed(direct_deploy)
    direct_vm.sender = donor
    direct_vm.value = BUDGET
    bounty_id = contract.open_bounty(
        TITLE,
        [PAGE_ONE, PAGE_TWO],
        [CRITERION_ONE, CRITERION_TWO],
        [6000, 4000],
        worker,
        "ref-1",
    )
    direct_vm.value = 0

    _mock_pages(direct_vm)
    _mock_answers(direct_vm)

    direct_vm.sender = caller
    contract.attest(bounty_id)
    return contract, bounty_id


def test_a_validator_accepts_the_same_bits(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    contract, bounty_id = _read(
        direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
    )

    assert contract.get_bounty(bounty_id)["released"] == "11"
    assert direct_vm.run_validator() is True


def test_a_validator_rejects_a_different_bit(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    _read(direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner)

    direct_vm.clear_mocks()
    _mock_pages(direct_vm)
    _mock_answers(direct_vm, second="SILENT")

    assert direct_vm.run_validator() is False


def test_a_validator_refuses_when_it_cannot_read_a_page(
    direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner
):
    _read(direct_vm, direct_deploy, direct_alice, direct_bob, direct_owner)

    # No page and no model: the validator cannot reproduce the bits.
    direct_vm.clear_mocks()

    assert direct_vm.run_validator() is False
