"""Bounty on studionet: one budget, its milestones, and the exits.

The register has no owner and no reset, so every assertion is a delta — a count, a
ledger total, a real balance — and the suite tolerates bounties and credits left
behind by an earlier run.

A live committee cannot be ordered to prove a milestone, so each bounty asserts
the law for whichever reading appears and reports it: a share is paid exactly when
the bit says so, and a page that can prove nothing pays nothing.

    pytest tests/integration -v -s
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

# Studio has been asking more than the fee its own client quotes: a send carrying
# only the quote comes back reverted at the EVM step, before any contract code
# runs, and the same send with a larger deposit goes through.
SEND_ATTEMPTS = 3

TITLE = "Ship the first public release"
BUDGET = 400
ATTEMPTS = 3

# The worker never signs anything: a share is paid to an address, so a literal
# address that is neither the donor nor a wallet in this repository is enough.
PAYEE = "0x2222222222222222222222222222222222222222"

BASE = "https://raw.githubusercontent.com/weels007/genlayer-bounty/main/testdata/"
PROVES_URL = BASE + "proves.txt"
UNGROUNDABLE_URL = BASE + "ungroundable.txt"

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
def deployment() -> dict:
    return _deployment()


@pytest.fixture(scope="module")
def contract(deployment) -> str:
    print(f"\n[bounty] contract {deployment['address']}")
    return deployment["address"]


@pytest.fixture(scope="module")
def account():
    return load_account("tester1")


@pytest.fixture(scope="module")
def opponent(account):
    """A second funded wallet. Without one there is nothing to be a stranger with."""
    try:
        other = load_account("tester2")
    except SystemExit:
        pytest.skip("no second wallet is configured; a stranger needs one")
    if _hex(other.address) == _hex(account.address):
        pytest.skip("the second wallet is the deployer; a stranger needs another")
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
        fees = None if attempt == 0 else _fees(client, 2**attempt)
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


def _read(client, contract, method, args=None):
    """Read a view, retrying a provider hiccup (a 502 is not an answer)."""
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


def _balance(client, contract):
    return int(_read(client, contract, "get_balance"))


def _invariant_holds(client, contract) -> bool:
    ledger = _ledger(client, contract)
    return int(ledger["total_in"]) == int(ledger["total_out"]) + int(
        ledger["locked_total"]
    )


def _wait_balance_drop(client, contract, before, amount, attempts=30, step=5):
    """Wait until the contract's real balance has fallen by exactly `amount`.

    An outgoing transfer is an external message that finalises after the call that
    emitted it, so the balance read straight after a call still shows the money
    inside the contract. Polling is the only way to see it leave.
    """
    last = _balance(client, contract)
    for _ in range(attempts):
        if before - last == amount:
            return last
        time.sleep(step)
        last = _balance(client, contract)
    return last


def _open(
    client,
    donor,
    contract,
    ref,
    pages,
    criteria,
    weights,
    value=BUDGET,
):
    before = len(_bounty_ids(client, contract))
    _expect_ok(
        client,
        donor,
        contract,
        "open_bounty",
        [TITLE, list(pages), list(criteria), list(weights), PAYEE, f"{ref}-{RUN}"],
        value=value,
        verify=lambda: len(_bounty_ids(client, contract)) > before,
    )
    ids = _bounty_ids(client, contract)
    assert len(ids) > before, "the bounty was not opened"
    return ids[-1]


# ---------------------------------------------------------------------------
# the register and the reading
# ---------------------------------------------------------------------------


def test_01_the_register_is_live(client, contract):
    rules = _read(client, contract, "get_rules")
    assert int(rules["min_budget"]) == 200
    assert int(rules["max_milestones"]) == 4
    assert int(rules["total_bps"]) == 10000
    assert int(rules["max_attempts"]) == ATTEMPTS

    summary = _read(client, contract, "get_summary")
    assert int(summary["bounties"]) >= 0
    assert _invariant_holds(client, contract)


def test_02_a_page_that_proves_nothing_pays_nothing(client, account, contract):
    """A page whose whole text is too short to quote can prove nothing.

    This is the one case a live committee is deterministic about: whatever the
    model answers, the quote cannot ground in that page, so the bit is `0`.
    """
    bounty_id = _open(
        client,
        account,
        contract,
        "e2e-ungroundable",
        [UNGROUNDABLE_URL],
        [CRITERION],
        [10000],
        value=200,
    )

    ledger_before = _ledger(client, contract)

    _expect_ok(
        client,
        account,
        contract,
        "attest",
        [bounty_id],
        verify=lambda: int(_bounty(client, contract, bounty_id)["attempts"]) > 0,
    )

    record = _bounty(client, contract, bounty_id)
    assert record["attempts"] == 1
    assert record["released_total"] == 0
    assert record["released"] == "0"
    assert record["status"] == "OPEN"

    ledger_after = _ledger(client, contract)
    assert int(ledger_after["total_out"]) == int(ledger_before["total_out"])
    assert _invariant_holds(client, contract)


def test_03_the_reading_is_consistent_with_the_money(client, account, contract):
    """Whatever the committee reads, the money follows the bits exactly."""
    bounty_id = _open(
        client,
        account,
        contract,
        "e2e-consistent",
        [PROVES_URL, UNGROUNDABLE_URL],
        [CRITERION, SECOND_CRITERION],
        [5000, 5000],
        value=BUDGET,
    )

    ledger_before = _ledger(client, contract)

    _expect_ok(
        client,
        account,
        contract,
        "attest",
        [bounty_id],
        verify=lambda: int(_bounty(client, contract, bounty_id)["attempts"]) > 0,
    )

    record = _bounty(client, contract, bounty_id)
    bits = record["released"]
    assert len(bits) == 2
    # The second page folds to nineteen letters, one short of the twenty a quote
    # needs, so no reading of it can prove anything.
    assert bits[1] == "0"

    expected = int(record["budget"]) * 5000 // 10000 if bits[0] == "1" else 0
    assert int(record["released_total"]) == expected

    ledger_after = _ledger(client, contract)
    moved = int(ledger_after["total_out"]) - int(ledger_before["total_out"])
    assert moved == expected, (
        "the bits and the money disagree: " f"{bits} paid {moved}, expected {expected}"
    )
    assert _invariant_holds(client, contract)

    milestones = _read(client, contract, "get_milestones", [bounty_id])["milestones"]
    assert len(milestones) == 2
    if bits[0] == "1":
        assert milestones[0]["released"] is True
        assert milestones[0]["quote"], "a proved milestone kept no quote"
    assert milestones[1]["released"] is False
    assert milestones[1]["quote"] == ""


def test_04_the_attempts_then_the_donor_reclaims(client, account, contract):
    """A bounty no page ever proved is closed, and the donor is made whole."""
    bounty_id = _open(
        client,
        account,
        contract,
        "e2e-reclaim",
        [UNGROUNDABLE_URL],
        [CRITERION],
        [10000],
        value=200,
    )

    for _ in range(ATTEMPTS):
        _expect_ok(
            client,
            account,
            contract,
            "attest",
            [bounty_id],
            verify=lambda: int(_bounty(client, contract, bounty_id)["attempts"]) > 0,
        )

    assert int(_bounty(client, contract, bounty_id)["attempts"]) == ATTEMPTS

    balance_before = _balance(client, contract)
    _expect_ok(
        client,
        account,
        contract,
        "reclaim",
        [bounty_id],
        verify=lambda: _bounty(client, contract, bounty_id)["status"] == "CLOSED",
    )

    record = _bounty(client, contract, bounty_id)
    assert record["status"] == "CLOSED"
    assert record["released_total"] == 0

    after = _wait_balance_drop(client, contract, balance_before, 200)
    assert balance_before - after == 200, (
        "the budget did not come back to the donor: "
        f"{balance_before} -> {after}"
    )
    assert _invariant_holds(client, contract)


def test_05_a_stranger_cannot_touch_the_bounty(client, account, opponent, contract):
    bounty_id = _open(
        client,
        account,
        contract,
        "e2e-stranger",
        [UNGROUNDABLE_URL],
        [CRITERION],
        [10000],
        value=200,
    )

    result = _attempt(client, opponent, contract, "cancel", [bounty_id])
    assert not _succeeded(result), f"a stranger cancelled the bounty: {result}"

    result = _attempt(client, opponent, contract, "reclaim", [bounty_id])
    assert not _succeeded(result), f"a stranger reclaimed the bounty: {result}"

    record = _bounty(client, contract, bounty_id)
    assert record["status"] == "OPEN"
    assert record["released_total"] == 0
    assert _invariant_holds(client, contract)

    # The donor, before any reading, is the one who can take it back.
    balance_before = _balance(client, contract)
    _expect_ok(
        client,
        account,
        contract,
        "cancel",
        [bounty_id],
        verify=lambda: _bounty(client, contract, bounty_id)["status"] == "CLOSED",
    )
    after = _wait_balance_drop(client, contract, balance_before, 200)
    assert balance_before - after == 200
    assert _invariant_holds(client, contract)
