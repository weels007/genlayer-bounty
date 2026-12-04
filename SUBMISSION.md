# Bounty — submission pack

**Work paid in stages, and each stage proved on its own page.**

## The idea

One donor locks one budget behind a title, a worker and up to four milestones.
Every milestone names its own `https` page and its own one-line criterion, and the
budget is split between them in basis points.

`attest` reads every milestone that has not been paid yet inside one
non-deterministic block, one prompt per milestone, and the whole decision is a bit
string with one bit per milestone. A bit of `1` pays that milestone's share to the
worker. A bit of `0` pays nothing and is not an accusation: the committee can
prove that a page shows the work and it cannot prove the absence of work.

An attestation that cannot fetch its page reverts, so it books no attempt and
`MAX_ATTEMPTS` is never reached by a page that stays empty or unreachable. The
donor's `reclaim` therefore also opens once the bounty has sat
`MAX_STALL_SECONDS` past the last attestation that completed: a share that was
already proved stays paid, and only what was never proved goes back.

The quotes and the digests are stored so a reader can check what each page said,
and no later call reads them as a decision.

## Deployed facts

| | |
|---|---|
| Network | GenLayer Studio — chainId `61999` (`0xf22f`) |
| Contract | [`0x9472e425720472e286C8885F3B306C13E5F6b4DA`](https://explorer-studio.genlayer.com/address/0x9472e425720472e286C8885F3B306C13E5F6b4DA) |
| Source revision | `d85c54d0db80` — the first twelve characters of the SHA-256 of `contracts/Bounty.py` |
| Owner | none: no pause, no setter, no upgrade path |
| Money | test GEN only |

`deployment.json` records the same address and revision: the Deploy Contract
workflow writes both together, and a fresh deployment replaces them together.
`python scripts/verify_deployment.py` recomputes that revision from the checkout
and fails if the contract has drifted from the recorded address.

## What is proven, and where

| Suite | Proves |
|---|---|
| **Direct**, in memory | opening, every refusal as a credit, the split, the per-milestone grounding, a partial payout, the dust rule, the attempt cap, the reclaim after the attempts and after the stall, the cancel, the validator's agreement on the bits, and the ledger invariant |
| **Studio**, live | a page that can prove nothing pays nothing, the attempts that follow, a stranger reaching for the pool, and a live reading whose payout is checked twice: the ledger moves, and the contract's real balance falls |
| **Money paths**, live | a budget below the floor as a credit and the credit withdrawn, a duplicate reference, a self-worker, a split that is not a whole, a stranger cancelling, an unearned reclaim, and a cancel that returns the whole budget |
| **Lint** | `genvm-lint check contracts/Bounty.py` |

Every public method — five writes and nine views — is exercised against the
deployed address. The evidence is the
[Actions](https://github.com/weels007/genlayer-bounty/actions) history.

The live suites sign with throwaway Studio accounts that live in Actions secrets —
one donor and one stranger — so no key material is committed.

## The review, point by point

| Asked for | Where it is proven |
|---|---|
| A bounded donor recovery after the first attestation, when an unpaid page becomes empty or unreachable | `tests/direct/test_milestones.py::test_a_later_attestation_that_fails_still_lets_the_donor_reclaim` — one share is proved, the next read finds an empty page and reverts without booking an attempt, `reclaim` is refused for the worker and then returns the rest on the clock; `::test_a_page_that_never_reads_again_lets_the_donor_reclaim` and `::test_a_reclaim_after_a_stall_keeps_the_shares_already_paid` cover the same clock with no further read at all |
| That the paid shares and the ledger accounting survive it | the same three tests assert `released_total` unchanged and `total_in == total_out + locked_total` after the refund |
| Recovery on the deployed register, not only in memory | `tests/integration/test_bounty.py::test_04_the_attempts_then_the_donor_reclaims` — three undecided readings on an ungroundable page, then the donor's budget comes back and the contract's real balance falls by exactly 200 |

The clock paths run in memory because `MAX_STALL_SECONDS` is chain time: a live run
cannot wait it out, and a page that has gone empty reverts before any attempt is
booked, which is the state the review is about. The deployed register still proves
the attempt-capped reclaim and the family of refusals.

## Limits, stated plainly

- **A budget is only worth what a page says.** A milestone is paid for a sentence
  its page contains, not for the work being good. A criterion that reads as taste
  will not be proved, and a page that says the right thing for the wrong reason
  still pays.
- **A page that changes while the committee reads it cannot be proved.** Two
  validators that read different text produce different bits, consensus writes
  nothing, and the bounty books an attempt instead of paying on a reading nobody
  agreed on. Three attempts, and the donor reclaims what is left.
- **A transaction is retried with a larger fee deposit.** Studio has been
  reverting sends that carry only the fee its client quotes, at the EVM step and
  before any contract code runs. The deploy script and both live suites retry with
  more. A reverted send never landed, so the retry is the same call rather than a
  second one.
- **Studio only.** No mainnet, no audited token, no upgrade path — by design.

## Try it

```bash
pip install -r requirements.txt

python scripts/verify_deployment.py     # the address is this source
pytest tests/direct -v                  # the whole register, in memory, milliseconds
pytest tests/integration -v -s          # the deployed register, live
pytest tests/e2e -v -s                  # the deployed register's money paths
```
