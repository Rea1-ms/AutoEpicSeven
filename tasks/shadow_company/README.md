# ShadowCompany — Shadow Information Broker's Request rewards

English-client event module. It opens **Battle → Seasonal → Shadow Company**,
selects **Request Rewards**, and checks the visible rank columns. A column
whose reward is unlocked answers with a `Receive Reward` popup (both item
stacks are granted); the task dismisses it and continues. Locked columns show
only a rank hint and already claimed columns do not respond, so both are safe
to check.

This task **only claims existing rewards**. It does not complete Request List
objectives, does not play Strategic Archive or Hall of Trials, and does not
change Shadow Company progress.

## Flow and safety

- Language gate: runs only for `global_en`.
- Opens Request Rewards first, then checks the seven rank columns visible in
  the current English layout. It never scrolls into or buys anything.
- A reward is logged only after the `Receive Reward` popup appears. The popup
  is closed with a safe blank-area click and the page is allowed to settle
  before the next column.
- A failed popup close or navigation stops the run with a 30-minute retry.
- On the observed account rank 1 reward (3 green crystals + 50 Shadow Coins)
  was claimed manually; later automatic scans correctly found no additional
  visible claimable reward.

## Configuration

Available under **Daily → Shadow Company: rank rewards**:

- `Scheduler.Enable` (default `false` in new profiles)
- `ShadowCompany.ClaimRequestRewards` (default `true`)

## Captured UI and verification

Fixtures in `tests/fixtures/global_en/`: `shadow_company_battle_entry.png`,
`shadow_company_rewards.png`, `shadow_company_reward_popup.png`,
`shadow_company_claimed.png`, `shadow_company_request_list.png` and
`shadow_company_locked.png`. Live run verified Battle → Seasonal navigation,
opening Request Rewards, scanning all seven columns with zero new claims
(rank 1 already claimed), Back navigation and the next-day delay.
