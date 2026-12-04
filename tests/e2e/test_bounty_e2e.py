"""Bounty end to end on the deployed register: the money paths around a reading.

No model is called here on purpose — the Studio suite covers the readings. This one
covers the refusals and the exits: a budget below the floor, the credit taken
back, a duplicate reference, a self-worker, a bad split, a stranger cancelling, a
reclaim that was not earned, and a cancel that returns the whole budget.

A reference is caller-scoped and permanent, so every reference carries the run's
start time.

    pytest tests/e2e -v -s
"""

import json
import re
import sys
import time
from pathlib import Path

import pytest
from genlayer_py import create_client, studionet

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from wallet import load_account  # noqa: E402

DEPLOYMENT_PATH = ROOT / "deployment.json"
ADDRESS_VALUE = re.compile(r"0x[0-9a-fA-F]{40}")

POLL_INTERVAL = 10_000
POLL_RETRIES = 60
RETRY_PAUSE = 20

# See the Studio suite: the network has been asking more than its client quotes,
# so a send reverted at the EVM step is tried again with a larger fee deposit.
SEND_ATTEMPTS = 3

TITLE = "Ship the first public release"
BUDGET = 200

# The worker never signs anything: a share is paid to an address, so a literal
# address that is neither the donor nor a wallet in this repository is enough.
PAYEE = "0x2222222222222222222222222222222222222222"
PAGE_ONE = (
    "https://raw.githubusercontent.com/weels007/genlayer-bounty/main/testdata/proves.txt"
)
PAGE_TWO = (
    "https://raw.githubusercontent.com/weels007/genlayer-bounty/main/testdata/ungroundable.txt"
)
CRITERION = "The page says the project shipped milestone one."
SECOND_CRITERION = "The page says the project shipped milestone two."

RUN = str(time.time_ns())


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _deployment() -> dict:
    if not DEPLOYMENT_PATH.exists():
        pytest.skip("no deployment.json yet; run the Deploy Contract workflow first")
    payload = json.loads(DEPLOYMENT_PATH.read_text(encoding="utf-8"))
    address = str(payload.get("address", "")).strip()
    if not ADDRESS_VALUE.fullmatch(address):
        pytest.skip(f"deployment.json has no usable address: {address!r}")
    return payload


@pytest.fixture(scope="module")
def contract() -> str:
    payload = _deployment()
    print(f"\n[bounty-e2e] contract {payload['address']}")
    return payload["address"]


@pytest.fixture(scope="module")
def account():
    return load_account("tester1")


@pytest.fixture(scope="module")
def opponent(account):
    """A second funded wallet, or None when only one is configured."""
    try:
        other = load_account("tester2")
    except SystemExit:
        return None
    if _hex(other.address) == _hex(account.address):
        return None
    return other


@pytest.fixture(scope="module")
def client(account):
    return create_client(studionet, account=account)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _hex(value) -> str:
    return str(value).lower().replace("0x", "")


def _succeeded(result) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("status_name") not in ("ACCEPTED", "FINALIZED"):
        return False
    leader = (result.get("consensus_data") or {}).get("leader_receipt")
    if isinstance(leader, list):
        leader = leader[0] if leader else None
    if isinstance(leader, dict):
        return leader.get("execution_result") == "SUCCESS"
    return str(result.get("tx_execution_result_name", "")) == "FINISHED_WITH_RETURN"


def _definite_rollback(result) -> bool:
    if not isinstance(result, dict):
        return False
    leader = (result.get("consensus_data") or {}).get("leader_receipt")
    if isinstance(leader, list):
        leader = leader[0] if leader else None
    return isinstance(leader, dict) and leader.get("execution_result") == "ERROR"


def _fees(client, factor: int):
    """The quoted fee distribution with the deposit multiplied, or None."""
    try:
        estimate = client.estimate_transaction_fees()
    except Exception:
        return None
    distribution = estimate.get("distribution")
    fee_value = estimate.get("feeValue")
    if not distribution or not fee_value:
        return None
    return {"distribution": distribution, "feeValue": int(fee_value) * factor}


def _attempt(client, account, contract, method, args=None, value=0):
    last = None
    for attempt in range(SEND_ATTEMPTS):
        # This suite is the money paths, and every call in it carries value:
        # Studio's quoted fee comes up short for those, so the first send already
        # deposits twice the quote and later sends multiply it.
        fees = _fees(client, 2 ** (attempt + 1))
        try:
            tx_hash = client.write_contract(
                contract,
                method,
                args=args or [],
                value=value,
                account=account,
                fees=fees,
            )
            return client.wait_for_transaction_receipt(
                tx_hash, retries=POLL_RETRIES, interval=POLL_INTERVAL
            )
        except Exception as error:
            last = error
            if "reverted" not in str(error).lower() or attempt == SEND_ATTEMPTS - 1:
                return error
            print(
                f"  {method}: the network reverted the send; trying again with a "
                f"deposit of {2 ** (attempt + 1)}x the quoted fee"
            )
            time.sleep(RETRY_PAUSE)
    return last


def _expect_ok(client, account, contract, method, args=None, value=0, verify=None):
    result = None
    for attempt in range(3):
        result = _attempt(client, account, contract, method, args, value)
        if _succeeded(result):
            return result
        if verify is not None and verify():
            return result
        if _definite_rollback(result):
            raise AssertionError(f"{method} was refused: {result}")
        if attempt < 2:
            print(f"  {method} did not reach consensus, retrying")
            time.sleep(RETRY_PAUSE)
    raise AssertionError(f"{method} did not reach consensus: {result}")


def _refusal(client, account, contract, method, args=None, value=0, credit=None):
    """Send a call the contract must refuse, and return the receipt that shows it.

    A receipt the network never decided changed nothing, so the call is sent again;
    a decided receipt is never sent twice, so one refusal cannot be credited twice.
    The credit is then read a few times, because a read straight after a receipt
    can still be answered by a replica that has not caught up with it.
    """
    result = None
    for attempt in range(3):
        result = _attempt(client, account, contract, method, args, value)
        if isinstance(result, dict) and result.get("status_name") in (
            "ACCEPTED",
            "FINALIZED",
        ):
            break
        if attempt < 2:
            print(f"  {method}: the call was not decided, sending it again")
            time.sleep(RETRY_PAUSE)
    assert isinstance(result, dict) and result.get("status_name") in (
        "ACCEPTED",
        "FINALIZED",
    ), f"{method} never reached a decision: {result}"

    if credit is not None:
        for _ in range(3):
            if _credit(client, contract, account) >= credit:
                break
            time.sleep(RETRY_PAUSE)
    return result


def _read(client, contract, method, args=None):
    last = None
    for attempt in range(3):
        try:
            return client.read_contract(contract, method, args=args or [])
        except Exception as error:
            last = error
            if attempt < 2:
                print(f"  {method} read failed, retrying: {error}")
                time.sleep(RETRY_PAUSE)
    raise last


def _bounty(client, contract, bounty_id):
    return _read(client, contract, "get_bounty", [bounty_id])


def _bounty_ids(client, contract):
    return list(_read(client, contract, "get_bounty_ids").get("ids", []))


def _ledger(client, contract):
    return _read(client, contract, "get_ledger")


def _credit(client, contract, who):
    return int(_read(client, contract, "get_credit", [who.address]))


def _balance(client, contract):
    return int(_read(client, contract, "get_balance"))


def _invariant_holds(client, contract) -> bool:
    ledger = _ledger(client, contract)
    return int(ledger["total_in"]) == int(ledger["total_out"]) + int(
        ledger["locked_total"]
    )


def _wait_balance_drop(client, contract, before, amount, attempts=30, step=5):
    last = _balance(client, contract)
    for _ in range(attempts):
        if before - last == amount:
            return last
        time.sleep(step)
        last = _balance(client, contract)
    return last


def _args(ref, worker=PAYEE, pages=None, criteria=None, weights=None):
    return [
        TITLE,
        list(pages or [PAGE_ONE, PAGE_TWO]),
        list(criteria or [CRITERION, SECOND_CRITERION]),
        list(weights or [6000, 4000]),
        worker,
        f"{ref}-{RUN}",
    ]


def _open(client, donor, contract, ref, value=BUDGET, **kwargs):
    before = len(_bounty_ids(client, contract))
    _expect_ok(
        client,
        donor,
        contract,
        "open_bounty",
        _args(ref, **kwargs),
        value=value,
        verify=lambda: len(_bounty_ids(client, contract)) > before,
    )
    ids = _bounty_ids(client, contract)
    assert len(ids) > before, "the bounty was not opened"
    return ids[-1]


# ---------------------------------------------------------------------------
# the refusals and the exits
# ---------------------------------------------------------------------------


def test_01_the_register_is_live(client, contract):
    rules = _read(client, contract, "get_rules")
    assert int(rules["min_budget"]) == 200
    assert _invariant_holds(client, contract)


def test_02_a_budget_below_the_floor_is_a_credit(client, account, contract):
    before = len(_bounty_ids(client, contract))
    credit_before = _credit(client, contract, account)

    result = _refusal(
        client,
        account,
        contract,
        "open_bounty",
        _args("e2e-floor"),
        BUDGET - 1,
        credit=credit_before + (BUDGET - 1),
    )
    assert len(_bounty_ids(client, contract)) == before, (
        "a budget below the floor opened a bounty: " f"{result}"
    )

    # A payable call is never reverted once value is attached: the contract
    # records a credit and answers "credit", so the batch is a successful call.
    assert _credit(client, contract, account) == credit_before + (BUDGET - 1)
    assert _invariant_holds(client, contract)


def test_03_the_credit_is_taken_back(client, account, contract):
    credit = _credit(client, contract, account)
    assert credit > 0, "there is no credit to take back"

    ledger_before = _ledger(client, contract)
    _expect_ok(
        client,
        account,
        contract,
        "withdraw_credit",
        verify=lambda: _credit(client, contract, account) == 0,
    )

    assert _credit(client, contract, account) == 0
    ledger_after = _ledger(client, contract)
    moved = int(ledger_after["total_out"]) - int(ledger_before["total_out"])
    assert moved == credit, f"the credit left as {moved}, expected {credit}"
    assert _invariant_holds(client, contract)


def test_04_a_duplicate_reference_is_a_credit(client, account, contract):
    ref = "e2e-duplicate"
    bounty_id = _open(client, account, contract, ref)
    assert bounty_id

    before = len(_bounty_ids(client, contract))
    credit_before = _credit(client, contract, account)

    result = _refusal(
        client,
        account,
        contract,
        "open_bounty",
        _args(ref),
        BUDGET,
        credit=credit_before + BUDGET,
    )
    assert len(_bounty_ids(client, contract)) == before, (
        "a duplicate reference opened a second bounty: " f"{result}"
    )
    assert _credit(client, contract, account) == credit_before + BUDGET, (
        "a duplicate reference was not left as a credit: " f"{result}"
    )
    assert _invariant_holds(client, contract)


def test_05_a_self_worker_is_a_credit(client, account, contract):
    before = len(_bounty_ids(client, contract))
    credit_before = _credit(client, contract, account)

    result = _refusal(
        client,
        account,
        contract,
        "open_bounty",
        _args("e2e-self", worker=account.address),
        BUDGET,
        credit=credit_before + BUDGET,
    )
    assert len(_bounty_ids(client, contract)) == before, (
        "the donor opened a bounty on itself: " f"{result}"
    )
    assert _credit(client, contract, account) == credit_before + BUDGET, (
        "the self-worker bounty was not left as a credit: " f"{result}"
    )
    assert _invariant_holds(client, contract)


def test_06_a_split_that_is_not_a_whole_is_a_credit(client, account, contract):
    before = len(_bounty_ids(client, contract))
    credit_before = _credit(client, contract, account)

    result = _refusal(
        client,
        account,
        contract,
        "open_bounty",
        _args("e2e-split", weights=[6000, 3000]),
        BUDGET,
        credit=credit_before + BUDGET,
    )
    assert len(_bounty_ids(client, contract)) == before, (
        "a split of 90 percent opened a bounty: " f"{result}"
    )
    assert _credit(client, contract, account) == credit_before + BUDGET, (
        "a split that is not a whole was not left as a credit: " f"{result}"
    )
    assert _invariant_holds(client, contract)


def test_07_a_stranger_cannot_cancel(client, account, opponent, contract):
    bounty_id = _open(client, account, contract, "e2e-stranger")
    if opponent is None:
        pytest.skip("no second wallet is configured; a stranger needs one")

    result = _attempt(client, opponent, contract, "cancel", [bounty_id])
    assert not _succeeded(result), f"a stranger cancelled the bounty: {result}"

    record = _bounty(client, contract, bounty_id)
    assert record["status"] == "OPEN"
    assert _invariant_holds(client, contract)


def test_08_a_reclaim_that_was_not_earned_is_refused(client, account, contract):
    bounty_id = _open(client, account, contract, "e2e-reclaim")

    result = _attempt(client, account, contract, "reclaim", [bounty_id])
    assert not _succeeded(result), (
        "a bounty nobody read was reclaimed: " f"{result}"
    )

    record = _bounty(client, contract, bounty_id)
    assert record["status"] == "OPEN"
    assert int(record["attempts"]) == 0
    assert _invariant_holds(client, contract)


def test_09_the_donor_cancels_and_the_budget_comes_back(client, account, contract):
    bounty_id = _open(client, account, contract, "e2e-cancel")

    balance_before = _balance(client, contract)
    ledger_before = _ledger(client, contract)

    _expect_ok(
        client,
        account,
        contract,
        "cancel",
        [bounty_id],
        verify=lambda: _bounty(client, contract, bounty_id)["status"] == "CLOSED",
    )

    record = _bounty(client, contract, bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 0

    ledger_after = _ledger(client, contract)
    moved = int(ledger_after["total_out"]) - int(ledger_before["total_out"])
    assert moved == BUDGET, f"the budget left as {moved}, expected {BUDGET}"

    after = _wait_balance_drop(client, contract, balance_before, BUDGET)
    assert balance_before - after == BUDGET
    assert _invariant_holds(client, contract)
