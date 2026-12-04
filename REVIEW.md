# What changed

`contracts/Bounty.py`: `reclaim` accepts the attempts spent OR the clock
(`MAX_STALL_SECONDS`, 2 days); it returns only what was never proved to the donor
while a proved share (600) stays paid. Proven by
`tests/direct/test_milestones.py::test_a_page_that_never_reads_again_lets_the_donor_reclaim`,
`::test_a_reclaim_after_a_stall_keeps_the_shares_already_paid`, and new
`::test_a_later_attestation_that_fails_still_lets_the_donor_reclaim`: after the
first attestation (600 paid), a failed read books no attempt, `reclaim` is refused,
then the clock returns the rest. Live
`tests/integration/test_bounty.py::test_04_the_attempts_then_the_donor_reclaims`
proves the attempts path (budget back, real balance −200; Studio 11m28s, money
paths 5m30s). The e2e suite was fixed to poll credits and re-send only an
undecided receipt. Address 0x9472…b4DA, revision d85c54d0db80.
