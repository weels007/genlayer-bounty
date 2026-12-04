# Bounty

**Work paid in stages, and each stage proved on its own page.**

<div align="center">

<p>
  <a href="https://github.com/weels007/genlayer-bounty/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/weels007/genlayer-bounty/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/weels007/genlayer-bounty/actions/workflows/live.yml"><img alt="Live suites" src="https://github.com/weels007/genlayer-bounty/actions/workflows/live.yml/badge.svg"></a>
  <a href="https://github.com/weels007/genlayer-bounty/actions/workflows/deploy-contract.yml"><img alt="Deploy contract" src="https://github.com/weels007/genlayer-bounty/actions/workflows/deploy-contract.yml/badge.svg"></a>
</p>

<p>
  <img alt="GenLayer Studio 61999" src="https://img.shields.io/badge/network-GenLayer%20Studio%2061999-e6c98b">
  <img alt="Python Intelligent Contract" src="https://img.shields.io/badge/contract-Python%20Intelligent%20Contract-957bff">
</p>

</div>

---

One donor locks one budget behind a title, a worker and up to four milestones.
Every milestone names its own `https` page and its own one-line criterion, and the
budget is split between them by weight.

Nobody is asked to trust a claim about the work. `attest` reads every milestone
that has not been paid inside one non-deterministic block, one prompt per
milestone, and the whole decision is a bit string with one bit per milestone. A
bit of `1` pays that milestone's share to the worker, and that is the only thing
that moves money.

A bit of `0` pays nothing, and it is not an accusation: a committee can prove that
a page shows the work, and it cannot prove that a page does not. So a milestone
that is not proven simply stays unpaid, and after `MAX_ATTEMPTS` attestations the
donor may reclaim whatever was never proved.

## Why it is a different contract

- **The money moves in shares, not in one go.** A milestone is paid the moment its
  own page proves it, so a bounty can be half done and half paid. The decision is
  a bit string, and the payout is the sum of the shares of the bits that are `1`.
- **A milestone is never re-read after it is paid.** The bits of the milestones
  that were already released are `1` without any fetch, so a second attestation
  costs one page per unpaid milestone and cannot take a share back.
- **Silence is the default, and it is honest.** An unproven milestone costs the
  worker nothing but the read: no bond is slashed, no attempt is a failure, and the
  contract never claims to know that work was not done.
- **The last milestone carries the dust.** Integer division never leaves a wei
  behind in a finished bounty: the last share is the whole remainder.

## Live on GenLayer Studio

`deployment.json` is the single source of truth: the **Deploy Contract** workflow
deploys the register once, writes the file, and commits it back to `main`.

| | |
|---|---|
| **Contract** | [`0x9472e425720472e286C8885F3B306C13E5F6b4DA`](https://explorer-studio.genlayer.com/address/0x9472e425720472e286C8885F3B306C13E5F6b4DA) |
| **Source revision** | `d85c54d0db80` — the first twelve characters of the SHA-256 of `contracts/Bounty.py` |
| **Network** | GenLayer Studio — chainId `61999` (`0xf22f`), test GEN only |
| **Evidence** | [Actions](https://github.com/weels007/genlayer-bounty/actions) — direct, Studio, money paths, every deployment |

The address is checked against this repository: `scripts/verify_deployment.py`
compares the recorded `revision` — the first twelve characters of the SHA-256 of
`contracts/Bounty.py`, written by the deploy script — with the checkout, and both
live suites refuse to run when the two disagree. A register with no owner cannot
be upgraded, so the address and the source have to be provably the same thing.

## Lifecycle

```mermaid
flowchart LR
  O["open_bounty(title, pages, criteria, weights) · budget"] --> P[OPEN<br/>budget locked]
  P -- "attest: reads every unpaid page" --> R{bit per milestone}
  R -- "one bit is 1" --> P2[that share pays the worker]
  R -- "every bit is 1" --> D[DONE<br/>the whole budget paid]
  R -- "no bit moved" --> P
  P2 --> P
  P -- "undecided ×3 → reclaim · the donor" --> C[CLOSED<br/>the rest back]
  P -- "cancel · the donor, before any read" --> C
```

## How a milestone is proved

| Step | What happens |
|---|---|
| **Open** | A title (8–200 chars), 1–4 milestones with one page and one criterion each, a split in basis points that sums to 10000, a worker, and a caller-scoped reference. All of it is frozen here. |
| **Read** | `attest` renders every unpaid milestone's page inside one non-deterministic block, capped at `MAX_PAGE_CHARS` each, and the model answers `PROVEN` or `SILENT` per milestone with a verbatim quote from that milestone's own page. |
| **Ground** | Each quote must appear in its own page after folding to letters and digits. A milestone whose quote cannot be grounded is not proved: it is silence, not a guess. |
| **Consensus** | Validators re-run every fetch and every prompt and must produce the same bit string. Disagreement writes nothing. The quotes and the digests are descriptive, and no later call reads them. |
| **Pay** | Every bit that turned `1` pays `budget × weight ÷ 10000` to the worker. The last milestone takes the remainder, so the budget always leaves in full. |
| **Decide** | When every bit is `1` the bounty is `DONE`. Anything else leaves it `OPEN` with an attempt booked. |

### Error taxonomy

| Tag | Meaning | Consensus behaviour |
|---|---|---|
| `[EXPECTED]` | bad input, wrong caller, a bounty in the wrong state | deterministic, must match |
| `[EXTERNAL]` | a milestone's page is empty | deterministic, recorded |
| `[TRANSIENT]` | network / 5xx, a page unreachable | both transient means agreement, retry |
| `[LLM_ERROR]` | a model response that is not JSON at all | always disagrees → new leader |

A reading the committee cannot parse is **not a proof**: an unreadable or
ambiguous answer proves nothing for that milestone, and a quote that cannot be
grounded in its own page proves nothing either. Neither reverts anything, because
a revert would roll the attempt back and a bounty nobody can read could never be
reclaimed.

## Money rules

Value enters as the donor's budget and leaves in exactly three ways.

- **`open_bounty` never reverts once value is attached.** A refused call — a
  budget below the floor or above the cap, a bad title, a milestone count out of
  bounds, a split that is not a whole, a duplicate page, a bad URL, a short
  criterion, a worker that is the donor itself — becomes a **credit** owned by the
  sender, withdrawable with `withdraw_credit`.
- **A proved milestone pays its share to the worker**, and only that.
- **`reclaim`** returns whatever was never proved, and only to the donor, once the
  attempts are spent **or** the bounty has sat `MAX_STALL_SECONDS` past the last
  attestation that completed. An attestation that cannot fetch its page reverts and
  books no attempt, so without that clock path a page that went empty or
  unreachable would leave the rest of the budget locked forever; a share that was
  already proved stays paid either way.
- **`cancel`** returns the whole budget to the donor before anybody has read the
  bounty.
- **The ledger is updated first and the transfer last**, so a failed transfer rolls
  both back together. Before paying out, the contract checks both the ledger and the
  real balance.

Invariant: `total_in == total_out + locked_total`, credits included.

## Contract API

**Write**

| Method | Who | Purpose |
|---|---|---|
| `open_bounty(title, pages, criteria, weights, worker, bounty_ref)` · payable | anyone | lock a budget behind proved milestones |
| `attest(bounty_id)` | anyone | read every unpaid page and pay the shares it proves |
| `reclaim(bounty_id)` | the donor, after the attempts or the stall | take back what was never proved |
| `cancel(bounty_id)` | the donor, before any read | take the whole budget back |
| `withdraw_credit()` | anyone with a credit | take back money from a refused call |

**View**

| Method | Returns |
|---|---|
| `get_bounty(id)` · `get_bounties()` · `get_bounty_ids()` | a bounty, all bounties, the id list |
| `get_milestones(id)` | every milestone's page, criterion, share, bit, quote and digest |
| `get_credit(address)` · `get_ledger()` · `get_balance()` | credits, `total_in`, `total_out`, `locked_total`, real balance |
| `get_summary()` · `get_rules()` | counters, and the bounds the contract enforces |

## Security review

| Risk | How Bounty answers it |
|---|---|
| Paying for work nobody checked | A share is paid only from a bit, and a bit is only `1` when the committee read the milestone's own page and grounded a quote in it. |
| Stored text steering a later decision | The compared field is the bit string. The quotes, the reasons and the digests are descriptive and no later call reads them as a decision. |
| A leader paying itself a share | The worker's address is frozen at `open_bounty` and is never the donor's; every payout goes to that stored address. |
| Re-reading a milestone to take a share back | A released bit is `1` without a fetch and a share is paid once: the second read cannot remove it. |
| A page that changes while it is being read | Two validators that read different text produce different bits, consensus writes nothing, and the bounty books an attempt instead of paying on a reading nobody agreed on. |
| An ungrounded citation paying a share | A quote has to appear in its own page, and one that cannot is silence, which pays nothing. |
| Funds locked forever | `reclaim` (the donor, after the attempts or `MAX_STALL_SECONDS` of failed reads) and `cancel` (the donor, before any read) are both exits, and a finished bounty has paid the whole budget. An empty or unreachable page books no attempt because the failure reverts, so the clock is the exit that needs no further reading. |
| Moves the goalposts | The title, the pages, the criteria, the weights and the worker are written once and never edited. |
| SSRF through a page | `https` only, no IP literal, no single-label host, no metadata aliases, alphabetic TLD. |
| Replay opening a second bounty | The reference is caller-scoped and recorded once. |
| Unbounded work | 500 bounties, 4 milestones, 3 attempts per bounty, capped strings, O(1) summary, no loop over a caller's own records. |

Residual risks, stated plainly:

- **A budget is only worth what a page says.** A milestone is paid for a sentence
  its page contains, not for the work being good: a criterion that reads as taste
  will not be proved, and a page that says the right thing for the wrong reason
  still pays.
- **A page that changes while the committee reads it cannot be proved.** Three
  attempts, and the donor reclaims what is left.
- **Test GEN only.** There is no mainnet path, no audited token, and the caps keep
  a demo bounded rather than being economic parameters.

## Testing

| Suite | What it covers | Run |
|---|---|---|
| **Direct** | opening, every refusal as a credit, the split, the per-milestone grounding, a partial payout, the dust rule, the attempt cap, the reclaim after the attempts, after a read that fails and after the stall, the cancel, and the consensus that binds the bits | `pytest tests/direct -v` |
| **Studio** | the deployed register: a page that can prove nothing pays nothing, a dispute with the attempts, a stranger reaching for the pool, and a live reading whose payout is checked twice — the ledger moves and the contract's real balance falls | `pytest tests/integration -v -s` |
| **End to end** | the money paths without a model: a budget below the floor, the credit taken back, a duplicate reference, a self-worker, a split that is not a whole, a stranger cancelling, an unearned reclaim, and a cancel that returns the budget | `pytest tests/e2e -v -s` |

Every assertion in the live suites is a delta, and every reference carries the
run's start time, so they can be re-run against the same register.

## Quick start

```bash
pip install -r requirements.txt

genvm-lint check contracts/Bounty.py   # forbidden imports, storage, nondet misuse
pytest tests/direct -v                 # the whole register, in memory, milliseconds
pytest tests/integration -v -s         # the deployed register, live
pytest tests/e2e -v -s                 # the deployed register's money paths

python scripts/deploy.py               # deploy once, record deployment.json
python scripts/verify_deployment.py    # the address on file is this source
```

The direct suite mocks every page and the model; the split, the bits, the dust
rule and every refund are exercised in memory.

The live suites sign with throwaway Studio accounts that the repository keeps in
Actions secrets — one donor and one stranger — so no key material is committed.

## Layout

```text
contracts/Bounty.py              the register
tests/direct/                     opening, milestones, consensus, views
tests/integration/                the deployed register, live
tests/e2e/                        the deployed register's money paths
testdata/proves.txt              a page that proves a milestone
testdata/ungroundable.txt        a page no quote can be grounded in
scripts/deploy.py                deploys once, records deployment.json
scripts/verify_deployment.py     the address on file is this contract
scripts/wallet.py                keystore from tests/ or a repository secret
deployment.json                  the deployed address (written by the workflow)
.github/workflows/               ci, live, deploy-contract
SUBMISSION.md                    the short pack for a reviewer
```

## Submission

[`SUBMISSION.md`](SUBMISSION.md) is the short pack for a reviewer: what the
contract is, the deployed facts, what each suite proves, and the limits that are
still true.

`python scripts/verify_deployment.py` proves the address and the source are the
same thing, which is the one claim a reviewer cannot check from the contract
alone.

## License

[MIT](LICENSE).
