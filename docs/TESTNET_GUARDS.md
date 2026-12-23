# EPK guard demo — BSC Testnet

Goal: show on a real chain that **DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's
trades — for an ordinary trading policy and for autonomous AI-agent sessions — using the **real
PancakeSwap V2 router** and **real Chainlink price feeds** on BSC Testnet (chainId 97).

Status: **done on 2026-12-23**, on an EPKVault **2.4.1** created through the **public 2.4.1
factory** — the same way any integrator's vault is created (SDK `networks.bscTestnet.epk.factory`). Its
registry and vault run the clocks of public test networks (`contracts/v2/EPKChains.sol`): a new release is
usable after a 5-minute public window, a vault upgrades 5 minutes after scheduling, and the vault's own
timelock for loosening its settings is 5 minutes. Production rules (7-day window, at least 2 days per upgrade,
a timelock of at least 1 hour) apply on every other chain. The guards are deployed from this repository's
code. Testnet only, test funds only, **not audited**. The main demo vault ([`TESTNET_V2.md`](TESTNET_V2.md))
is a separate vault.

What this proves: the listed attacks were rejected on-chain in these scenarios, and allowed trades went
through at fair prices. It is **not** a guarantee that no other attack exists — see
[`GUARDS_v2.md`](GUARDS_v2.md) §2 for what the guards do not cover. Step **A11** shows a fix of the fifth
internal review (A5-2, [SECURITY_REVIEW_v2.md §1e](SECURITY_REVIEW_v2.md)): tokens sent to a router — an
allowed destination — could be swept by anyone, so DexGuard refuses any token transfer to a router.

## Setup

- **Guard of the trading policy and of session envelope 1:** CompositeGuard = ThreatFeed V2 (checked first)
  + DexGuard (PancakeSwap V2 router only; tokens WBNB, BUSD, tUSD; 1 % slippage against Chainlink;
  swaps expire within 10 minutes; at most 0.001 BNB / 10 tokens per trade).
- **Prices:** BNB and BUSD from the real Chainlink BNB/USD and BUSD/USD feeds. tUSD is the demo's own test
  stablecoin with a fixed $1 test feed, and a small tUSD/WBNB pool on the real router. Anyone can trade
  with that pool and move its price; only the demo admin can mint tUSD. So before setup and before trading
  the scripts check the pool against Chainlink and, if it is more than 0.1 % away, the admin trades it back
  to the Chainlink price. On this run the pool was a little off before setup, so the admin sold 0.04 freshly
  minted tUSD into it; before trading it was at the price.
- **Session envelope 2** has the same calls but no guard — to show that an agent cannot use it to reach
  the router.
- **Roles** (separate testnet keys, local `.env`, never committed): admin, two guardians, recovery, session
  manager, operator (signs and submits the trading policy's batches), AI agent, ThreatFeed responder, a
  supplier (payee) and an attacker address that must never receive anything.

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.1 implementation (the current public release) | [0x6Fd530e72590f8860D5c66F95597E3685Ef65E65](https://testnet.bscscan.com/address/0x6Fd530e72590f8860D5c66F95597E3685Ef65E65) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138](https://testnet.bscscan.com/address/0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138) |
| EPKVaultFactory for 2.4.1 — the SDK's public factory | [0x251B9939A2F9A5dA21F212De54d7CF127196bFe0](https://testnet.bscscan.com/address/0x251B9939A2F9A5dA21F212De54d7CF127196bFe0) |
| EPKVault 2.4.1 guard demo vault (proxy) | [0x1BBf00c9d7BaC15D9f33eD062037Eb8fb111eBf9](https://testnet.bscscan.com/address/0x1BBf00c9d7BaC15D9f33eD062037Eb8fb111eBf9) |
| DexGuard (with the 2026-11-08 fixes) | [0x9B67712dfe24C3325c2D9459eC27f6EF347F5Bc7](https://testnet.bscscan.com/address/0x9B67712dfe24C3325c2D9459eC27f6EF347F5Bc7) |
| ThreatFeed V2 (ThreatFeedGuard) | [0x6866E70C1178eFb239015C1813A3034358aB12B9](https://testnet.bscscan.com/address/0x6866E70C1178eFb239015C1813A3034358aB12B9) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0xDC476856BFC361F4b9Ac29bB23e871f9EEB008fC](https://testnet.bscscan.com/address/0xDC476856BFC361F4b9Ac29bB23e871f9EEB008fC) |
| tUSD — the guard demo's test stablecoin | [0xc58699856ED5c978F7bf47e46650Bdb23d9bB119](https://testnet.bscscan.com/address/0xc58699856ED5c978F7bf47e46650Bdb23d9bB119) |
| fixed $1 test feed for tUSD | [0xD246D8d4d58d7b444159Bd8cFf9B6fb00f27105C](https://testnet.bscscan.com/address/0xD246D8d4d58d7b444159Bd8cFf9B6fb00f27105C) |
| PancakeSwap V2 router (BSC Testnet, not ours) | [0xD99D1c33F9fC3444f8101754aBC46c52416550D1](https://testnet.bscscan.com/address/0xD99D1c33F9fC3444f8101754aBC46c52416550D1) |
| PancakeSwap tUSD/WBNB pool, kept at the Chainlink price by the demo admin | [0x6d370d9654daafda5d0bb89080e1d7b7c2f80c9e](https://testnet.bscscan.com/address/0x6d370d9654daafda5d0bb89080e1d7b7c2f80c9e) |
| BUSD (BSC Testnet, not ours) | [0x78867BbEeF44f2326bF8DDd1941a4439382EF2A7](https://testnet.bscscan.com/address/0x78867BbEeF44f2326bF8DDd1941a4439382EF2A7) |
| PancakeSwap WBNB/BUSD pool (BSC Testnet, not ours) | [0x85ecdcdd01ebe0bfd0aba74b81ca6d7f4a53582b](https://testnet.bscscan.com/address/0x85ecdcdd01ebe0bfd0aba74b81ca6d7f4a53582b) |
| Chainlink BNB / USD (BSC Testnet) | [0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526](https://testnet.bscscan.com/address/0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526) |
| Chainlink BUSD / USD (BSC Testnet) | [0x9331b55D9830EF609A2aBCfAc0FBCE050A52fdEa](https://testnet.bscscan.com/address/0x9331b55D9830EF609A2aBCfAc0FBCE050A52fdEa) |

## What happened

| # | What | Transaction | Result |
|---|---|---|---|
| D1 | setup: admin puts the demo pool at the Chainlink price (sells 0.040131199523183527 freshly minted tUSD into it) | [0xca016476…](https://testnet.bscscan.com/tx/0xca0164764c258ae1d933f08a804cdeae83ab5cf57bcf96e429837ddf13a8b7f6) | success |
| D2 | admin creates a new EPKVault 2.4.1 through the PUBLIC 2.4.1 factory (5-minute test-network upgrade clocks) | [0x6a48f22e…](https://testnet.bscscan.com/tx/0x6a48f22e1c5705a50cb132375af59ea3ea2f627d93bc3fa2278deed7108de837) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0x1770b537…](https://testnet.bscscan.com/tx/0x1770b537375438303a95a2fa11863e7c929dbc4310f30e6a026a185e49d7efc2) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0xa54e0e79…](https://testnet.bscscan.com/tx/0xa54e0e799f3159c8b4b2437646a38368bda67ef919ff2c3835d39fddc06ff5a1) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0x6099ebae…](https://testnet.bscscan.com/tx/0x6099ebae0809ed77695aff9a979515ade5dd7bf5ad477614d96910cd140158b2) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0x8acfb190…](https://testnet.bscscan.com/tx/0x8acfb19075b05958a0bd3ce4dcc4b1bed1b15c7059acc1a5c13f25bf115379e9) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0xfb3d7279…](https://testnet.bscscan.com/tx/0xfb3d7279a1bd0f36019d50b0b24354843eea3f2d7e88271e775a2a03304e7fa8) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0xc8189614…](https://testnet.bscscan.com/tx/0xc8189614292262c33bcadc6413594c609350be746dcc091efae58c76b7ed2d35) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0xd710756d…](https://testnet.bscscan.com/tx/0xd710756dbc30d629b64866f1f08eda6b49c62bd33093ac2c25d31e6bf6ffad90) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0x314b5af5…](https://testnet.bscscan.com/tx/0x314b5af50ffc894f22571d8cb4bcc7eb572e356b8a7cb71946735fc06c71c531) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0x0fe270c6…](https://testnet.bscscan.com/tx/0x0fe270c6c513c378ade8f9186d6ae81f047c52ad54f03a35b1927cfe478098ae) | success |
| A3 | operator key signs a swap on the REAL WBNB/BUSD pool at that pool's own quote — in that block the pool paid 4.1 % more than the Chainlink price (the guard refuses only a price more than 1 % below it), so it is a fair trade and the guard lets it through (a bad price is refused in A2) | [0x1c2ad17f…](https://testnet.bscscan.com/tx/0x1c2ad17f0022ace0da4af2b40c763f36b833a0b7ef4d26cf8e238bbb85745dc0) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0x07aca4b3…](https://testnet.bscscan.com/tx/0x07aca4b3dab408ba5f6f496435a0f020131ef93bafc44c4bf6f9a3fe7e599c56) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0x0f83ea0e…](https://testnet.bscscan.com/tx/0x0f83ea0e63aa284f9357a914e442346e3aba29aa4ac8a1d8cc021c21e4c69e31) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0xcb748ae7…](https://testnet.bscscan.com/tx/0xcb748ae78e96bac9b4593e3e19081cfcb71665926644b97095e159c0e68d7115) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0x59e1241e…](https://testnet.bscscan.com/tx/0x59e1241e5560bd14de82a3d659a3ac433ee20474312dbfe480bbb9d63e722d31) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0xe31d1ebd…](https://testnet.bscscan.com/tx/0xe31d1ebd426a5e33a8b297311fe9a2ac5e9256febe816cf7ca6d6a3e1b4a9b66) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (CAKE) | [0x19f99822…](https://testnet.bscscan.com/tx/0x19f998225a75db570920da5f982c4200820557df1091b7d0f68a4ad34a63f90b) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0x0f5ffa08…](https://testnet.bscscan.com/tx/0x0f5ffa08a4524965f64e60fd74663e5df4b903053ee06a3dcc059eacabeb728d) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0x0d474fd0…](https://testnet.bscscan.com/tx/0x0d474fd0c405006950c784e97f88e22bef202da129bf7ef286d9f0dc6c758eb4) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0x6841d0d2…](https://testnet.bscscan.com/tx/0x6841d0d24e4cc29f16a0d2cb6108fc88cf919d93fa593e7a7de73f89d810d11a) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0x6f53dcf3…](https://testnet.bscscan.com/tx/0x6f53dcf322694295f8c88a7e0e2e571b5ffd4ea916418e9f4aefd6f88ce1655f) | **rejected**: `RecipientNotAllowed` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0x961558f6…](https://testnet.bscscan.com/tx/0x961558f6bdfeef219bac68cef531d2a7598824f0c38b24552fd35f5a91110b64) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0x745b0866…](https://testnet.bscscan.com/tx/0x745b08662f88777b3f53f40a184695d68904ece1fb56fa039434d981544f4e8f) | **rejected**: `BlockedAddress` |

**Prices.** The vault's own trade (S1) received 0.0449 tUSD for 0.0001 BNB — 99.5 % of the Chainlink value — and
the AI agent's trade inside the guarded session (S6) 0.0449 tUSD (99.6 %). A swap that accepts any price is refused
on-chain with `PriceTooLow` (A2).

**A3 — the real WBNB/BUSD pool, at its own quote.** This third-party pool on BSC Testnet is not always mispriced.
During this run it paid 0.0470 BUSD for 0.0001 BNB — **4.1 % more** than the Chainlink price — so the trade
was fair for the vault and DexGuard let it through: the guard compares every swap with Chainlink and refuses only
a worse price, it does not refuse a pool. Whenever the pool's quote falls more than 1 % below Chainlink, the same
signed swap is refused with `PriceTooLow`, as in A2. A3 was sent first and alone: a trade that
goes through uses up the operator's next batch nonce, and attack signatures prepared before it would no longer be
valid. The other attacks were signed after it (`prepareAttacks()` again, without A3), so every one of them fails on
its own check, not on a stale signature. The plain-wallet comparison trade (`control()`)
was not run: with the pool above Chainlink it would show nothing.

During all attacks not a single tUSD left the vault, and the attacker address received nothing.

## Check it yourself

```bash
python scripts/v2/verify_evidence.py --evidence deployments/bsc-testnet/epk-guards-evidence.json --doc docs/TESTNET_GUARDS.md
```

Python 3 only — no Foundry, no keys. It checks the chain id, every contract's code hash (and, with
`--build` after `forge build` — this repository's source —, that the vault implementation, the factory, the vault proxy and the three
guards equal this repository's build), that the implementation is pinned in the registry and that the vault
proxy points to it, every transaction's sender and target, the events and exact amounts of the successful
steps, and the revert reason of every attack — **STRICT** from the execution traces saved in
`deployments/bsc-testnet/traces/` right after sending. The script asks several free public nodes in turn
(see "How long history lasts" in [TESTNET_V2.md](TESTNET_V2.md)); what no node asked can answer is reported
as OLD, never as passed.

Last run 2026-12-23, right after the demo, with the default nodes: **114 checks OK, 0 mismatches, 0 OLD** — all
11 attack reasons STRICT, no tUSD left the vault (`deployments/bsc-testnet/verification/2026-12-23-guards-report.txt` and the
raw node answers `2026-12-23-guards-rpc-snapshot.json`). With `--build`: **120 checks OK** — the vault
implementation, the factory, the vault proxy and the three guards equal this repository's build byte for byte
(`2026-12-23-guards-build-report.txt`).

## How it was run

As for the main demo ([`TESTNET_V2.md`](TESTNET_V2.md#how-it-was-run)), every `forge script` that sends also got
`--legacy --with-gas-price 1gwei`, the `python` steps ran with `ETH_GAS_PRICE=1000000000 ETH_PRIORITY_GAS_PRICE=1000000000`,
and the error of each rejected attack in the results files was taken from its saved execution trace. A3 was sent on
its own first (see above): `epk-guards-attacks.json` was reduced to A3, sent with `demo_attacks.py`, prepared again with
`prepareAttacks()`, and the other attacks were sent without it.

```bash
forge script scripts/v2/DeployGuardDemo.s.sol:DeployGuardDemo --rpc-url $BSC_RPC_URL --broadcast --slow
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "allowed()" --rpc-url $BSC_RPC_URL --broadcast --slow
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "prepareAttacks()" --rpc-url $BSC_RPC_URL
python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-guards-attacks.json
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "blockSupplier()" --rpc-url $BSC_RPC_URL --broadcast
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "prepareBlocked()" --rpc-url $BSC_RPC_URL
python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-guards-blocked.json
python scripts/v2/build_guards_evidence.py
```
