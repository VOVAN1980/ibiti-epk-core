# EPK guard demo — BSC Testnet

Goal: show on a real chain that **DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's
trades — for an ordinary trading policy and for autonomous AI-agent sessions — using the **real
PancakeSwap V2 router** and **real Chainlink price feeds** on BSC Testnet (chainId 97).

Status: **done on 2026-12-10**, on an EPKVault **2.4.0** created through the **public 2.4.0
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
  to the Chainlink price. On this run the pool had moved before setup, so the admin swapped 0.0074 BNB for
  tUSD into it; before trading it was at the price.
- **Session envelope 2** has the same calls but no guard — to show that an agent cannot use it to reach
  the router.
- **Roles** (separate testnet keys, local `.env`, never committed): admin, two guardians, recovery, session
  manager, operator (signs and submits the trading policy's batches), AI agent, ThreatFeed responder, a
  supplier (payee) and an attacker address that must never receive anything.

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.0 implementation (the current public release) | [0xB391b1a92AEb6891DbC2f987eb5d117FC62FCc9E](https://testnet.bscscan.com/address/0xB391b1a92AEb6891DbC2f987eb5d117FC62FCc9E) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x56B66a65300b2344c22191FD27a3C3Dccc958dfC](https://testnet.bscscan.com/address/0x56B66a65300b2344c22191FD27a3C3Dccc958dfC) |
| EPKVaultFactory for 2.4.0 — the SDK's public factory | [0x0d0D4F2590962816Fc9dA07CF55Fa9E645D4DD67](https://testnet.bscscan.com/address/0x0d0D4F2590962816Fc9dA07CF55Fa9E645D4DD67) |
| EPKVault 2.4.0 guard demo vault (proxy) | [0x304339F733E76bDfD7750cB631A48907019e7D2A](https://testnet.bscscan.com/address/0x304339F733E76bDfD7750cB631A48907019e7D2A) |
| DexGuard (with the 2026-11-08 fixes) | [0xFfA943e8DE9079B5286Ba92E89d3BbAFAcC7840b](https://testnet.bscscan.com/address/0xFfA943e8DE9079B5286Ba92E89d3BbAFAcC7840b) |
| ThreatFeed V2 (ThreatFeedGuard) | [0x5060Da95F8E84695a81E39681e87ec8e4EA91BbB](https://testnet.bscscan.com/address/0x5060Da95F8E84695a81E39681e87ec8e4EA91BbB) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0x3D406EeD096997d3e68fB52AE229E1C7d5B0ACf0](https://testnet.bscscan.com/address/0x3D406EeD096997d3e68fB52AE229E1C7d5B0ACf0) |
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
| D2 | admin creates a new EPKVault 2.4.0 through the PUBLIC 2.4.0 factory (5-minute test-network upgrade clocks) | [0x096d55e0…](https://testnet.bscscan.com/tx/0x096d55e093e5c7797af37a3dd28f4144657c4ac181c6f973cc54674e8a0d3e40) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0x7669e60d…](https://testnet.bscscan.com/tx/0x7669e60df83597bb23dc599c112f7637150f2e60e1892b4ae9aeb7dcbfad7c03) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0x034d1fea…](https://testnet.bscscan.com/tx/0x034d1fea80c9526a13400bc8d25a72cd548248f39a6996e01a9bd612f1a5d3fb) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0x3e076f60…](https://testnet.bscscan.com/tx/0x3e076f60c83a0e973c9eb732c1678a2d86185492972166d1e701fa1d7b746544) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0x1731d4f5…](https://testnet.bscscan.com/tx/0x1731d4f53f684318cb978c7f991b01918059417ed0123fb92ca60863b0a6a0d0) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0xc4eaf1c0…](https://testnet.bscscan.com/tx/0xc4eaf1c0d11f7627902810d5bb7136646f0ee8e28b9155ce8ad37be69c11af82) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0x74a1e05a…](https://testnet.bscscan.com/tx/0x74a1e05a30a16d99f983315f884595e5d623aa5a9b1a56fc84c99c403304412c) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0x5a36878f…](https://testnet.bscscan.com/tx/0x5a36878f365f78180bf829f2018bdb03ca20b04feb7093f4c8e64b4c3a3a1071) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0xdd3b100f…](https://testnet.bscscan.com/tx/0xdd3b100f0fac112398e3601add4b452aa84732bce3ec124510cd267b68e15df5) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0x63717ef0…](https://testnet.bscscan.com/tx/0x63717ef0212219b0a82671a2e9e8ef44d54d86fbee14041e6f1c7716428320ef) | success |
| A3 | operator key signs a swap on the REAL WBNB/BUSD pool at that pool's own quote — in that block the pool paid 6.8 % more than the Chainlink price (the guard refuses only a price more than 1 % below it), so it is a fair trade and the guard lets it through (a bad price is refused in A2) | [0x445ca04a…](https://testnet.bscscan.com/tx/0x445ca04a6fd23c0d116355ef01f93120c18abe77f1e76353ae722b5ecfc4698b) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0xb355ded7…](https://testnet.bscscan.com/tx/0xb355ded756e59b67db1b7dfd92a7299e147dd65c93fc89e43669f7fc0711d30c) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0xf6ed47eb…](https://testnet.bscscan.com/tx/0xf6ed47eb01176fc35cafe9fea96ab0e0e557b4ee2779ae3290573e14100a0803) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0xc5bb514c…](https://testnet.bscscan.com/tx/0xc5bb514ced1f6de528d786051a4fdd2aae6c85aad4388f2686ed3db3ef83fef6) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0x92a317a7…](https://testnet.bscscan.com/tx/0x92a317a77032a0fa605aa43c714cee03618a6ed5c92a953b2c2163ae9c46fc5a) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0x8e702e42…](https://testnet.bscscan.com/tx/0x8e702e427ca5bd23967d6d7fe873360fa48fd268cf9f0bbf2c4d42c5d1c062e7) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (CAKE) | [0x5cc3d107…](https://testnet.bscscan.com/tx/0x5cc3d1078127841e003e9ac95e919119cdd2b28de212e6b0e0de9b1ad7e2cf28) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0x095bae5b…](https://testnet.bscscan.com/tx/0x095bae5b35e004a58de9f38aa58058d53a805c243d94cd38f69ddc80742b7791) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0x37214e85…](https://testnet.bscscan.com/tx/0x37214e8590213e832cc8f23125b6d2dabf0328671ad1257788da28df164488e9) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0xfc30f1fc…](https://testnet.bscscan.com/tx/0xfc30f1fc01609592d8a7f1c10ba9a342229446e5494e4280fdec2980a2e360d2) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0x365369b1…](https://testnet.bscscan.com/tx/0x365369b16c6f32b52d488c5d166b9bacb72794088c18172a993c3c689a0c2398) | **rejected**: `RecipientNotAllowed` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0x134272a7…](https://testnet.bscscan.com/tx/0x134272a7bf0e56aca9c29e79b708a6ecade6f1c4e2432702ed9c1d7dfdd9690c) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0x8007bf31…](https://testnet.bscscan.com/tx/0x8007bf311bda447548c64c87b930df38704afd13a0c4ffa376fd3454233a8cb6) | **rejected**: `BlockedAddress` |

**Prices.** The vault's own trade (S1) received 0.0440 tUSD for 0.0001 BNB — 99.6 % of the Chainlink value — and
the AI agent's trade inside the guarded session (S6) 0.0440 tUSD (99.6 %). A swap that accepts any price is refused
on-chain with `PriceTooLow` (A2).

**A3 — the real WBNB/BUSD pool, at its own quote.** This third-party pool on BSC Testnet is not always mispriced.
During this run it paid 0.0471 BUSD for 0.0001 BNB — **6.8 % more** than the Chainlink price — so the trade
was fair for the vault and DexGuard let it through: the guard compares every swap with Chainlink and refuses only
a worse price, it does not refuse a pool. Whenever the pool's quote falls more than 1 % below Chainlink, the same
signed swap is refused with `PriceTooLow`, as in A2. Because A3 went through, it used up the operator's next
batch nonce, and the attack signatures prepared together with it were no longer valid. That first round was
therefore signed again and sent again (`prepareAttacks()` without A3); the table lists only that second round,
where every attack fails on its own check, not on a stale signature. The plain-wallet comparison trade (`control()`)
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

Last run 2026-12-11, right after the demo, with the default nodes: **111 checks OK, 0 mismatches, 0 OLD** — all
11 attack reasons STRICT, no tUSD left the vault (`deployments/bsc-testnet/verification/2026-12-11T0049Z-guards-report.txt` and the
raw node answers `2026-12-11T0049Z-guards-rpc-snapshot.json`). With `--build`: **117 checks OK** — the vault
implementation, the factory, the vault proxy and the three guards equal this repository's build byte for byte
(`2026-12-11T0049Z-guards-build-report.txt`).

## How it was run

As for the main demo ([`TESTNET_V2.md`](TESTNET_V2.md#how-it-was-run)), every `forge script` that sends also got
`--legacy --with-gas-price 1gwei`, the `python` steps ran with `ETH_GAS_PRICE=1000000000 ETH_PRIORITY_GAS_PRICE=1000000000`,
and the error of each rejected attack in the results files was taken from its saved execution trace. After the first
`demo_attacks.py` round (see A3 above), `prepareAttacks()` ran again, A3 was taken out of
`epk-guards-attacks.json`, and the round was sent again; A3's result from the first round was kept.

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
