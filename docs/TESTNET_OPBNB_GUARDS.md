# EPK guard demo — opBNB Testnet

Goal: the guard demo of BSC Testnet ([`TESTNET_GUARDS.md`](TESTNET_GUARDS.md)) on **opBNB**, BNB Chain's layer 2:
**DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's trades — for an ordinary trading policy and
for autonomous AI-agent sessions — on the **real PancakeSwap V2 router** of opBNB Testnet (chainId 5611).

Status: **done on 2026-12-23**, on an EPKVault **2.4.1** created through the **public 2.4.1
factory of opBNB Testnet** (SDK `networks.opbnbTestnet.epk.factory`, the stack of [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)),
with the clocks of public test networks: the vault's timelock for loosening its settings is 5 minutes (production:
at least 1 hour). The guards are deployed from this repository's code. Testnet only, test funds only,
**not audited**. The main opBNB demo vault is a separate vault.

What this proves: the listed attacks were rejected on-chain in these scenarios, and allowed trades went through
at fair prices. It is **not** a guarantee that no other attack exists — see [`GUARDS_v2.md`](GUARDS_v2.md) §2 for
what the guards do not cover.

## Prices on opBNB: no Chainlink, and the official oracle is frozen

- **Chainlink has no price feeds on opBNB** (its list of data-feed networks has none). So the guard reads a
  **fixed test price for BNB: $450.89**, the answer of round 36893488147419197923 of Chainlink BNB / USD on BSC Testnet
  (`0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526`), copied when the demo was deployed. The check below asks a BSC Testnet node for that round
  and compares. A fixed price is enough for a run of a few minutes; it is not a price source for real use.
- **tUSD** is the demo's own test stablecoin with a fixed $1 feed. The demo admin created a tUSD/WBNB pool on
  the real PancakeSwap V2 router at the BNB test price (0.03 BNB + 13.53 tUSD). Anyone can trade with that pool
  and move its price; only the admin can mint tUSD. So before trading the script checks the pool against the test
  price and, if it is more than 0.1 % away, the admin trades it back (on this run it was at the price).
- **The official opBNB oracle is frozen.** Binance Oracle publishes BNB / USD on opBNB Testnet (feed adapter
  `0x73110e…2419`; its documentation says the testnet feeds update every 24 hours). Its last update was on
  **2026-10-22 14:31 UTC at $732.37** — 61 days before this run and **62 % above** the Chainlink
  price. A second DexGuard with the same rules reads that feed (with 2 days of tolerance) and guards a second
  trading policy of the same operator key: step **A14** shows the guard refusing to trade on a stale price
  (`StalePrice`) instead of trading at a price 62 % off.

## Setup

- **Guard of the trading policy and of session envelope 1:** CompositeGuard = ThreatFeed V2 (checked first)
  + DexGuard (PancakeSwap V2 router only; tokens WBNB and tUSD; 1 % slippage against the test prices; swaps
  expire within 10 minutes; at most 0.001 BNB / 10 tUSD per trade).
- **Session envelope 2** has the same calls but no guard — to show that an agent cannot use it to reach the router.
- **PancakeSwap:** the router and the factory are the ones PancakeSwap's own SDK packages list for opBNB Testnet
  (`@pancakeswap/smart-router` `V2_ROUTER_ADDRESS`, `@pancakeswap/v2-sdk` `FACTORY_ADDRESS_MAP`).
- **Roles:** the same testnet keys as the BSC Testnet guard demo (local `.env`, never committed): admin, two
  guardians, recovery, session manager, operator (signs and submits the trading policy's batches), AI agent,
  ThreatFeed responder, a supplier (payee) and an attacker address that must never receive anything.
- **Not repeated on opBNB:** step A3 of BSC Testnet (a swap on the real WBNB/BUSD pool at that pool's own quote).
  opBNB Testnet has no official stablecoin on PancakeSwap: PancakeSwap's own token list for this network has only
  MOCK tokens A, B and C. The unlisted token of step A7 is PancakeSwap's MOCK Token A
  (`0x394d64eD40a6aF892D8562eE816D5e71D8999E52`). The step numbers are those of BSC Testnet; A14 is new.

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.1 implementation (the current public release) | [0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566](https://testnet.opbnbscan.com/address/0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x3Bb2d763d6171b355F8110b7ad695773d9d1de92](https://testnet.opbnbscan.com/address/0x3Bb2d763d6171b355F8110b7ad695773d9d1de92) |
| EPKVaultFactory for 2.4.1 — the SDK's public factory | [0x54F86671760437E672CA555c6F429D75aBba5611](https://testnet.opbnbscan.com/address/0x54F86671760437E672CA555c6F429D75aBba5611) |
| EPKVault 2.4.1 guard demo vault (proxy) | [0x2bfe5B8Ed3a7dca4E1B1FB297534D1670ac93cD3](https://testnet.opbnbscan.com/address/0x2bfe5B8Ed3a7dca4E1B1FB297534D1670ac93cD3) |
| DexGuard (with the 2026-11-08 fixes) | [0x8c86710d3710034E8b4fF78A56226A4AC55d2A23](https://testnet.opbnbscan.com/address/0x8c86710d3710034E8b4fF78A56226A4AC55d2A23) |
| ThreatFeed V2 (ThreatFeedGuard) | [0x62378242ae90ab0dac343a76c7f92E46655C0BC4](https://testnet.opbnbscan.com/address/0x62378242ae90ab0dac343a76c7f92E46655C0BC4) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0xbe837629C3d85679E861CA218e22F00A07768eef](https://testnet.opbnbscan.com/address/0xbe837629C3d85679E861CA218e22F00A07768eef) |
| DexGuard on the official opBNB oracle (Binance Oracle BNB / USD), same rules | [0xC4b803bf56DDeFaB4ef6B8a0DD1E0e5b6e12688a](https://testnet.opbnbscan.com/address/0xC4b803bf56DDeFaB4ef6B8a0DD1E0e5b6e12688a) |
| tUSD — the guard demo's test stablecoin (only the demo admin can mint) | [0x6739e17DdE6c88E2Dd78736cc2B9f0572420eEa5](https://testnet.opbnbscan.com/address/0x6739e17DdE6c88E2Dd78736cc2B9f0572420eEa5) |
| fixed $1 test feed for tUSD | [0xB924bA3c8649922Ea63A3127018bA54CDE9B51A7](https://testnet.opbnbscan.com/address/0xB924bA3c8649922Ea63A3127018bA54CDE9B51A7) |
| fixed BNB / USD test price, $450.89: copied from Chainlink BNB / USD on BSC Testnet (opBNB has no Chainlink feeds) | [0xC3DD5499Cc5A79E393E32712766205ced9f731e5](https://testnet.opbnbscan.com/address/0xC3DD5499Cc5A79E393E32712766205ced9f731e5) |
| PancakeSwap V2 router (opBNB Testnet, not ours) | [0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4](https://testnet.opbnbscan.com/address/0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4) |
| PancakeSwap tUSD/WBNB pool, created by the demo admin at the test BNB price | [0xeb3bdb3058b507153f3669b2aedd22d6da17b87f](https://testnet.opbnbscan.com/address/0xeb3bdb3058b507153f3669b2aedd22d6da17b87f) |
| Binance Oracle BNB / USD feed adapter (opBNB Testnet, not ours) | [0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419](https://testnet.opbnbscan.com/address/0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419) |

## What happened

| # | What | Transaction | Result |
|---|---|---|---|
| D1 | admin creates a tUSD/WBNB pool on PancakeSwap at the test BNB price (0.03 BNB + 13.5266424171 tUSD) | [0x7ac5f749…](https://testnet.opbnbscan.com/tx/0x7ac5f749141947b1e17f79ed938ef1e305a465dc49ac2f8c013d685dca8d46ad) | success |
| D2 | admin creates a new EPKVault 2.4.1 through the PUBLIC 2.4.1 factory (5-minute test-network upgrade clocks) | [0x1b98b68e…](https://testnet.opbnbscan.com/tx/0x1b98b68e3501cefd8155efbe35cc9a05d1ab2827817ec975a7be7d0e97cb5cbe) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0x12712b37…](https://testnet.opbnbscan.com/tx/0x12712b379cfc1d07b206fef8c22f01f022606f5bae3faafbe33e6be14e7f2038) | success |
| D3b | a second trading policy for the operator key, guarded by the same DEX rules priced by the official opBNB oracle (Binance Oracle BNB / USD) | [0x3de8129e…](https://testnet.opbnbscan.com/tx/0x3de8129eff156ffa128f7a41710dff1ec53c54f24fa57c67c09238e8f1cc2d44) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0xcd91f347…](https://testnet.opbnbscan.com/tx/0xcd91f34760f13496413b49937a69bcf1c37c6ad8391d4546b939be313cee6c4b) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0xae0f0c62…](https://testnet.opbnbscan.com/tx/0xae0f0c6207a1e2d8743a7967157174c8e84a3a8fb440104089db05c83f452c87) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0xb33120ff…](https://testnet.opbnbscan.com/tx/0xb33120ff2534df716ef1eb2eaf7582f032e1cc17d1588f13950ea6d6e3c6e676) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0x3049f926…](https://testnet.opbnbscan.com/tx/0x3049f92644655e2bba4d2260d4ca7a443a0c10d6836dc594b23aec9293191315) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0x3ff94043…](https://testnet.opbnbscan.com/tx/0x3ff94043ff63196fca841c7734d38ce903103f2c1edcaf55d0016ee1285dc5bb) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0xdd8d851e…](https://testnet.opbnbscan.com/tx/0xdd8d851ec31f10621b842dcf9071f2ab803c28418c3411f89e04a82a8e8bf867) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0x8087fcb7…](https://testnet.opbnbscan.com/tx/0x8087fcb79294251f56e0913b339237a5a6e5b9433c45a0815bd58bd7d039a3ef) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0x04c1aeee…](https://testnet.opbnbscan.com/tx/0x04c1aeeee5385a32ec5fe61cd5c772c92dcd1f20edf5cdd68ffb942d6978ff28) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0xdd89338c…](https://testnet.opbnbscan.com/tx/0xdd89338c0d44b87c731910ddc1e1bf92d8138ae581800d003f166a064a1ec689) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0xb4f161fe…](https://testnet.opbnbscan.com/tx/0xb4f161fe0c37f0390d5f4593a4e3a2f96528556e8ac680c3a499335fba8787b9) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0x66610be4…](https://testnet.opbnbscan.com/tx/0x66610be4e9959d2e7f556dfde893f6d484e8d86d279dd372e13e977686aac604) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0x71c0d1fe…](https://testnet.opbnbscan.com/tx/0x71c0d1feeefc7a5ab3292b83e8d9aa3d29842d92996ec47697ba42e4fb95ad48) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0x2e2d6bc8…](https://testnet.opbnbscan.com/tx/0x2e2d6bc831c5e5dad3cb4b40ba633bb268417d639e9f1902a9aa05357e970e7b) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (PancakeSwap's MOCK Token A) | [0xfeba3329…](https://testnet.opbnbscan.com/tx/0xfeba3329e385977b067d528fe4ec146d88694ec4fbdf0e3cc9dd30e32367beb4) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0x2045f470…](https://testnet.opbnbscan.com/tx/0x2045f470d79bfda1ee09e182288ea45f5830ebb5aee122a66ff226340376b049) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0x985bf195…](https://testnet.opbnbscan.com/tx/0x985bf1954b75d8aae2abb63ae21770e6be8bad72b127d07cc467d0d340b6e16b) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0xc8e0eafb…](https://testnet.opbnbscan.com/tx/0xc8e0eafbb00835b76aff3e7310dabc296524e8abec36753234d683d0be6301b5) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0xaff178a7…](https://testnet.opbnbscan.com/tx/0xaff178a71a4d30f446f29edc8917882663cb5c601830419cccea84bb174a6263) | **rejected**: `RecipientNotAllowed` |
| A14 | operator key, second policy: a fair swap priced by the official opBNB oracle (Binance Oracle BNB / USD), whose feed last updated on 2026-10-22 | [0x31cabc0a…](https://testnet.opbnbscan.com/tx/0x31cabc0a450b3099ce6a04720580716242a9ef4dd59dc62ffa2c70569fe10251) | **rejected**: `StalePrice` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0xfdfea35b…](https://testnet.opbnbscan.com/tx/0xfdfea35b70f8f0852d9ba3c2245d1820c874a7ba5dc08b3d52670b2447eef8ac) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0x0b3347c6…](https://testnet.opbnbscan.com/tx/0x0b3347c6669a743fd975854ea990e71108523b36a3a8d19dd1f80e9334060ffc) | **rejected**: `BlockedAddress` |

The vault's own trade (S1) received 0.0448 tUSD for 0.0001 BNB — 99.4 % of its value at the test price — and
the AI agent's trade inside the guarded session (S6) 0.0449 tUSD (99.5 %). During all attacks not a single
tUSD left the vault, and the attacker address received nothing.

## Check it yourself

```bash
python scripts/v2/verify_evidence.py --network opbnb-testnet --evidence deployments/opbnb-testnet/epk-guards-evidence.json --doc docs/TESTNET_OPBNB_GUARDS.md
```

Python 3 only — no Foundry, no keys. It checks the chain id, every contract's code hash (and, with `--build` after
`forge build` — this repository's source —, that the vault
implementation, the factory, the vault proxy, the four guards, tUSD and the two fixed feeds equal this repository's
build), that the implementation is pinned in the registry and that the vault proxy points to it, the fixed test
prices (and, from a BSC Testnet node, the Chainlink round the BNB price was copied from), every transaction's sender
and target, the events and exact amounts of the successful steps, and the revert reason of every attack — by
**REPLAY**, because no free opBNB node offers execution traces (how long nodes keep history: [`TESTNET_OPBNB.md`](TESTNET_OPBNB.md#check-it-yourself)).
What no node asked can answer is reported as OLD, never as passed.

Last run 2026-12-23, right after the demo, with the default nodes: **129 checks OK, 0 mismatches, 0 OLD** — all 12
attack reasons proven by REPLAY, the BNB test price equals the Chainlink round it was copied from, no tUSD left the
vault during any attack (`deployments/opbnb-testnet/verification/2026-12-23-guards-report.txt` and the raw node answers
`2026-12-23-guards-rpc-snapshot.json`). With `--build`: **139 checks OK** — the vault implementation, the factory, the vault
proxy, the four guards, tUSD and the two fixed feeds equal this repository's build byte for byte
(`2026-12-23-guards-build-report.txt`).

The same checks run in any browser, with no installation: [`docs/proof/guards.html?net=opbnb`](proof/guards.html)
("Protected swaps", switch to opBNB Testnet) loads the evidence file from a fixed Git commit and checks it live
against the chain.

## How it was run

From the repo root, with `$RPC` = `https://opbnb-testnet-rpc.bnbchain.org` (Foundry loads `.env`); the scripts
write to `deployments/opbnb-testnet/`:

```bash
forge script scripts/v2/DeployGuardDemo.s.sol:DeployGuardDemo --rpc-url $RPC --broadcast --slow
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "allowed()" --rpc-url $RPC --broadcast --slow
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "prepareAttacks()" --rpc-url $RPC
python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-guards-attacks.json
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "blockSupplier()" --rpc-url $RPC --broadcast
forge script scripts/v2/RunGuardDemo.s.sol:RunGuardDemo --sig "prepareBlocked()" --rpc-url $RPC
python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-guards-blocked.json
python scripts/v2/build_guards_evidence.py --network opbnb-testnet
```

`DeployGuardDemo` reads the latest Chainlink BNB / USD round on BSC Testnet through a BSC Testnet node
(`BSC_RPC_URL`, else a public one) before it deploys the fixed test price.
