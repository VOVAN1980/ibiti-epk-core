# EPK guard demo — BSC Testnet

Goal: show on a real chain that **DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's
trades — for an ordinary trading policy and for autonomous AI-agent sessions — using the **real
PancakeSwap V2 router** and **real Chainlink price feeds** on BSC Testnet (chainId 97).

Status: **done on 2026-12-24**, on an EPKVault **2.4.2** created through the **public 2.4.2
factory** — the same way any integrator's vault is created (SDK `networks.bscTestnet.epk.factory`). Its
registry and vault run the clocks of public test networks (`contracts/v2/EPKChains.sol`): a new release is
usable after a 5-minute public window, a vault upgrades 5 minutes after scheduling, and the vault's own
timelock for loosening its settings is 5 minutes. Production rules (7-day window, at least 2 days per upgrade,
a timelock of at least 1 hour) apply on every other chain. The guards are deployed from this repository's
code. Testnet only, test funds only, **not audited**. The main demo vault ([`TESTNET_V2.md`](TESTNET_V2.md))
is a separate vault.

What this proves: the listed attacks were rejected on-chain in these scenarios, and allowed trades went
through at fair prices. It is **not** a guarantee that no other attack exists — see
[`GUARDS_v2.md`](GUARDS_v2.md) §2 for what the guards do not cover. Step **A11** shows a fix of our own audit
(R7-5, [SECURITY_REVIEW_v2.md §1g](SECURITY_REVIEW_v2.md)): tokens sent to a router can be swept by anyone. From 2.4.2 a
router is a *spender*, not an allowed payee, so the vault itself refuses the transfer (`DestinationNotAllowed`), before
any guard is asked.

## Setup

- **Guard of the trading policy and of session envelope 1:** CompositeGuard = ThreatFeed V2 (checked first)
  + DexGuard (PancakeSwap V2 router only; tokens WBNB, BUSD, tUSD; 1 % slippage against Chainlink;
  swaps expire within 10 minutes; at most 0.001 BNB / 10 tokens per trade).
- **Prices:** BNB and BUSD from the real Chainlink BNB/USD and BUSD/USD feeds. tUSD is the demo's own test
  stablecoin with a fixed $1 test feed, and a small tUSD/WBNB pool on the real router. Anyone can trade
  with that pool and move its price; only the demo admin can mint tUSD. So before setup and before trading
  the scripts check the pool against Chainlink and, if it is more than 0.1 % away, the admin trades it back
  to the Chainlink price. On this run the pool was a little off, so the admin sold 0.26 freshly
  minted tUSD into it before setup and 0.03 before trading.
- **Session envelope 2** has the same calls but no guard — to show that an agent cannot use it to reach
  the router.
- **Roles** (separate testnet keys, local `.env`, never committed): admin, two guardians, recovery, session
  manager, operator (signs and submits the trading policy's batches), AI agent, ThreatFeed responder, a
  supplier (payee) and an attacker address that must never receive anything.

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.2 implementation (the current public release) | [0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a](https://testnet.bscscan.com/address/0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x8983E0644f95364b133AD56ba45e006BE54041BD](https://testnet.bscscan.com/address/0x8983E0644f95364b133AD56ba45e006BE54041BD) |
| EPKVaultFactory for 2.4.2 — the SDK's public factory | [0x6058f288453136946f6e5E5071dB975804e69B1a](https://testnet.bscscan.com/address/0x6058f288453136946f6e5E5071dB975804e69B1a) |
| EPKVault 2.4.2 guard demo vault (proxy) | [0xE6466cCa2035F570F82ad8f270950ac83b0c0c3F](https://testnet.bscscan.com/address/0xE6466cCa2035F570F82ad8f270950ac83b0c0c3F) |
| DexGuard (with the 2026-11-08 fixes) | [0x75d88947272Cb7801FFcD5BC8ff1b58E322A93b0](https://testnet.bscscan.com/address/0x75d88947272Cb7801FFcD5BC8ff1b58E322A93b0) |
| ThreatFeed V2 (ThreatFeedGuard) | [0x40F35DF9B6Ff7BcE360DD51B73B529340dE47a90](https://testnet.bscscan.com/address/0x40F35DF9B6Ff7BcE360DD51B73B529340dE47a90) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0x58845d95C1B9226fcE2676d8d07F911266D89E1e](https://testnet.bscscan.com/address/0x58845d95C1B9226fcE2676d8d07F911266D89E1e) |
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
| D1 | setup: admin puts the demo pool at the Chainlink price (sells 0.25654607250144809 freshly minted tUSD into it) | [0xac4dac34…](https://testnet.bscscan.com/tx/0xac4dac34cf719293c552a585618de4b9d6d3ddffa9252c62e64632161e265bf1) | success |
| D2 | admin creates a new EPKVault 2.4.2 through the PUBLIC 2.4.2 factory (5-minute test-network upgrade clocks) | [0xc1bdce4b…](https://testnet.bscscan.com/tx/0xc1bdce4b3065bb3a5adb74123a79991d1216199172a51058ca4fab9ef1390056) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0x350cb0a1…](https://testnet.bscscan.com/tx/0x350cb0a18d71a99c7855df3a9baf5227f8394e5aa59adf5525e346a063e8a413) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0xf45f470a…](https://testnet.bscscan.com/tx/0xf45f470a1377642ce6d54a36397cbc2d7d0683bcc746b1cdb500c5422ef4c4f3) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0x4476435a…](https://testnet.bscscan.com/tx/0x4476435af47a6675443586a8789c8b7a2b5f588ed9946bcafc80313dbde02880) | success |
| P1 | before trading: admin puts the demo pool at the Chainlink price (sells 0.028663595271778181 freshly minted tUSD into it) | [0xe2e3729e…](https://testnet.bscscan.com/tx/0xe2e3729e007a7a41b6742e8285ade06083197f049452c15d8d6bba66af1d00a2) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0xb8daa185…](https://testnet.bscscan.com/tx/0xb8daa185a52a307a9d8bfbbdad47b5be1f634608adf5cf5e382b582c065ec81d) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0xa3d74369…](https://testnet.bscscan.com/tx/0xa3d74369ffd17da95eccf0ec855611e4f62362f843d1246d5218315a61cdd9cd) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0x352a3dfd…](https://testnet.bscscan.com/tx/0x352a3dfd483d165a2b4a0109fc7d6dcf4e3dd3e6547c6c835b69df9974847670) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0xcf64d7f8…](https://testnet.bscscan.com/tx/0xcf64d7f8a894458e5b6cf0dd6850a8d1745cd6504ab6a41e0c8205664d00d5b0) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0xeab8e398…](https://testnet.bscscan.com/tx/0xeab8e398bb8d17e795d038fdf11f4da8fdf3819614a1cb99a1dfc9cacc2b90d7) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0xa03216d6…](https://testnet.bscscan.com/tx/0xa03216d6bcd6494bef619653f3262bdc897fb992975828440e245450ac1137e3) | success |
| A3 | operator key signs a swap on the REAL WBNB/BUSD pool at that pool's own quote — in that block the pool paid 0.8 % more than the Chainlink price (the guard refuses only a price more than 1 % below it), so it is a fair trade and the guard lets it through (a bad price is refused in A2) | [0x9183f6c5…](https://testnet.bscscan.com/tx/0x9183f6c570b0339695b7db259c133eacddc15a983ff6a2ae51ad7179656d7888) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0x1fe92351…](https://testnet.bscscan.com/tx/0x1fe9235114d54cabffcdad7d1e1c1b4d35df8244080ab9e54b849b64742935a3) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0x4a211195…](https://testnet.bscscan.com/tx/0x4a211195680afda2686d26ad03b01c9b36243a0826bb24318fe5d7042c2775a2) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0x21d577de…](https://testnet.bscscan.com/tx/0x21d577de99ae3136d6006893ffae3184efe558c0d531e239ef73685ee8ace2d6) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0xbdc8aa63…](https://testnet.bscscan.com/tx/0xbdc8aa63bcf8131b503f0cce7be78c5abf2459faa8dc3f12080b466432129335) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0x5f700787…](https://testnet.bscscan.com/tx/0x5f700787b9d76f3960ef79d5e6331b5f42a002d6599b73c425540382ef19425e) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (CAKE) | [0x9ac8e070…](https://testnet.bscscan.com/tx/0x9ac8e0703845aa3ff796f8ff05e389aca38e0cf06aea4483155f4d13b6ffaac1) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0x7430e28e…](https://testnet.bscscan.com/tx/0x7430e28e44afcb6f0e62eddad12e27d3cb7d04ef85cd588a3781cc3c25857fad) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0xfb49ccfb…](https://testnet.bscscan.com/tx/0xfb49ccfb7a8eaadc5ec26b9b52be2bdcfd5bfc4bec11e9d4c58ef8c8381919eb) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0x6b8d1b24…](https://testnet.bscscan.com/tx/0x6b8d1b24218b723e8e1fa8fced03d5c7bd32c0b7abc4fe3f78f70e8196fbe987) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0x7c36125c…](https://testnet.bscscan.com/tx/0x7c36125c63ed2485b430bd3a8e5e0c8b18ce98f6ddbbf211665afb3bcd41303b) | **rejected**: `DestinationNotAllowed` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0x4fc2097d…](https://testnet.bscscan.com/tx/0x4fc2097da10657f38d556363664d19abf495c5aa19510a58e380f9486b5552e3) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0x9f94a2cc…](https://testnet.bscscan.com/tx/0x9f94a2cc5f1493b2504873d15df823ceab16659095e7bc75f25e87401dbc6021) | **rejected**: `BlockedAddress` |

**Prices.** The vault's own trade (S1) received 0.0462 tUSD for 0.0001 BNB — 99.5 % of the Chainlink value — and
the AI agent's trade inside the guarded session (S6) 0.0462 tUSD (99.6 %). A swap that accepts any price is refused
on-chain with `PriceTooLow` (A2).

**A3 — the real WBNB/BUSD pool, at its own quote.** This third-party pool on BSC Testnet is not always mispriced.
During this run it paid 0.0468 BUSD for 0.0001 BNB — **0.8 % more** than the Chainlink price — so the trade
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

Last run 2026-12-24, right after the demo, with the default nodes: **117 checks OK, 0 mismatches, 0 OLD** — all
11 attack reasons STRICT, no tUSD left the vault (`deployments/bsc-testnet/verification/2026-12-24-guards-report.txt` and the
raw node answers `2026-12-24-guards-rpc-snapshot.json`). With `--build`: **127 checks OK** — the vault
implementation, the factory, the vault proxy and the three guards equal this repository's build byte for byte
(`2026-12-24-guards-build-report.txt`).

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
