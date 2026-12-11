# EPK guard demo — opBNB Testnet

Goal: the guard demo of BSC Testnet ([`TESTNET_GUARDS.md`](TESTNET_GUARDS.md)) on **opBNB**, BNB Chain's layer 2:
**DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's trades — for an ordinary trading policy and
for autonomous AI-agent sessions — on the **real PancakeSwap V2 router** of opBNB Testnet (chainId 5611).

Status: **done on 2026-12-10**, on an EPKVault **2.4.0** created through the **public 2.4.0
factory of opBNB Testnet** (SDK `networks.opbnbTestnet.epk.factory`, the stack of [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)),
with the clocks of public test networks: the vault's timelock for loosening its settings is 5 minutes (production:
at least 1 hour). The guards are deployed from this repository's code. Testnet only, test funds only,
**not audited**. The main opBNB demo vault is a separate vault.

What this proves: the listed attacks were rejected on-chain in these scenarios, and allowed trades went through
at fair prices. It is **not** a guarantee that no other attack exists — see [`GUARDS_v2.md`](GUARDS_v2.md) §2 for
what the guards do not cover.

## Prices on opBNB: no Chainlink, and the official oracle is frozen

- **Chainlink has no price feeds on opBNB** (its list of data-feed networks has none). So the guard reads a
  **fixed test price for BNB: $440.05**, the answer of round 36893488147419197175 of Chainlink BNB / USD on BSC Testnet
  (`0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526`), copied when the demo was deployed. The check below asks a BSC Testnet node for that round
  and compares. A fixed price is enough for a run of a few minutes; it is not a price source for real use.
- **tUSD** is the demo's own test stablecoin with a fixed $1 feed. The demo admin created a tUSD/WBNB pool on
  the real PancakeSwap V2 router at the BNB test price (0.03 BNB + 13.20 tUSD). Anyone can trade with that pool
  and move its price; only the admin can mint tUSD. So before trading the script checks the pool against the test
  price and, if it is more than 0.1 % away, the admin trades it back (on this run it was at the price).
- **The official opBNB oracle is frozen.** Binance Oracle publishes BNB / USD on opBNB Testnet (feed adapter
  `0x73110e…2419`; its documentation says the testnet feeds update every 24 hours). Its last update was on
  **2026-10-22 14:31 UTC at $732.37** — 49 days before this run and **66 % above** the Chainlink
  price. A second DexGuard with the same rules reads that feed (with 2 days of tolerance) and guards a second
  trading policy of the same operator key: step **A14** shows the guard refusing to trade on a stale price
  (`StalePrice`) instead of trading at a price 66 % off.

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
| EPKVault 2.4.0 implementation (the current public release) | [0xc389da518ee4597417E29d1686cE84d057a85FFD](https://testnet.opbnbscan.com/address/0xc389da518ee4597417E29d1686cE84d057a85FFD) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5](https://testnet.opbnbscan.com/address/0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5) |
| EPKVaultFactory for 2.4.0 — the SDK's public factory | [0xF0e8814072101e942Ab0c399305B406c5DCDF418](https://testnet.opbnbscan.com/address/0xF0e8814072101e942Ab0c399305B406c5DCDF418) |
| EPKVault 2.4.0 guard demo vault (proxy) | [0x5De20C22EB96AA300d400dB30F7068aC06cd3af0](https://testnet.opbnbscan.com/address/0x5De20C22EB96AA300d400dB30F7068aC06cd3af0) |
| DexGuard (with the 2026-11-08 fixes) | [0xf4771af722E0380CE241d38E49cD0f8d2EEa90ED](https://testnet.opbnbscan.com/address/0xf4771af722E0380CE241d38E49cD0f8d2EEa90ED) |
| ThreatFeed V2 (ThreatFeedGuard) | [0x59FB3F95119480261514c6115ea1CBfFc6e43265](https://testnet.opbnbscan.com/address/0x59FB3F95119480261514c6115ea1CBfFc6e43265) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0x2fb8686C715cE4063aBdffC4432D165196114a90](https://testnet.opbnbscan.com/address/0x2fb8686C715cE4063aBdffC4432D165196114a90) |
| DexGuard on the official opBNB oracle (Binance Oracle BNB / USD), same rules | [0x938C220B8cec1e6979cbCe53AD51bc9B1E7b3F25](https://testnet.opbnbscan.com/address/0x938C220B8cec1e6979cbCe53AD51bc9B1E7b3F25) |
| tUSD — the guard demo's test stablecoin (only the demo admin can mint) | [0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db](https://testnet.opbnbscan.com/address/0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db) |
| fixed $1 test feed for tUSD | [0x6f1BAE153931a618878DFe4323e5bE5d9b69B1d6](https://testnet.opbnbscan.com/address/0x6f1BAE153931a618878DFe4323e5bE5d9b69B1d6) |
| fixed BNB / USD test price, $440.05: copied from Chainlink BNB / USD on BSC Testnet (opBNB has no Chainlink feeds) | [0xF4611c4B8B1F98dC18AEaD4082EBCbCB3f3CC1F7](https://testnet.opbnbscan.com/address/0xF4611c4B8B1F98dC18AEaD4082EBCbCB3f3CC1F7) |
| PancakeSwap V2 router (opBNB Testnet, not ours) | [0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4](https://testnet.opbnbscan.com/address/0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4) |
| PancakeSwap tUSD/WBNB pool, created by the demo admin at the test BNB price | [0xdf82547e068a2553195d7b09747f4058146fda69](https://testnet.opbnbscan.com/address/0xdf82547e068a2553195d7b09747f4058146fda69) |
| Binance Oracle BNB / USD feed adapter (opBNB Testnet, not ours) | [0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419](https://testnet.opbnbscan.com/address/0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419) |

## What happened

| # | What | Transaction | Result |
|---|---|---|---|
| D1 | admin creates a tUSD/WBNB pool on PancakeSwap at the test BNB price (0.03 BNB + 13.2015800037 tUSD) | [0xfb5f854c…](https://testnet.opbnbscan.com/tx/0xfb5f854cb5f7968309963d86cdb66527186c66fba2ae2a0901768a69a45349b9) | success |
| D2 | admin creates a new EPKVault 2.4.0 through the PUBLIC 2.4.0 factory (5-minute test-network upgrade clocks) | [0xc9bd7d4b…](https://testnet.opbnbscan.com/tx/0xc9bd7d4b8a875004d1d932a3b7e87c01952bf267a6b57f457c64fc3bc54bfba6) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0xb02204ec…](https://testnet.opbnbscan.com/tx/0xb02204ec82e01656a6bd48dcc4b2001ef9c3bcae0dadbf3380d85c189950b8e2) | success |
| D3b | a second trading policy for the operator key, guarded by the same DEX rules priced by the official opBNB oracle (Binance Oracle BNB / USD) | [0xb9c9e745…](https://testnet.opbnbscan.com/tx/0xb9c9e74525e6eb67cc10121594f44650b8d600ac34f80804d5896efdcec4e5cd) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0xd2184fa6…](https://testnet.opbnbscan.com/tx/0xd2184fa6068f2c95e2972c55096e786ecbb5ebad3970b61cd96600264241df9d) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0x7cae7bea…](https://testnet.opbnbscan.com/tx/0x7cae7beaf8325a231f07a4153a80c34e45e6e5ed67d239aa5ce9a90a643fcdab) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0x76a8ab52…](https://testnet.opbnbscan.com/tx/0x76a8ab5251f8965607cceb0355e5b01471e5e839ebd298f57f38979e615a40d5) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0x30ad0bc9…](https://testnet.opbnbscan.com/tx/0x30ad0bc9fe32d6ec293a64e53dba238f17bfdd7bc65bc60cdf85126aeb2c14a0) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0x66a4fd6d…](https://testnet.opbnbscan.com/tx/0x66a4fd6d3e01db05abdf0428f37e78f81b9ec821584fca8292fc4c9933fc030b) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0x43103ca8…](https://testnet.opbnbscan.com/tx/0x43103ca8fd5076fea0d6d67fb2d725c548df263173fa2e303cf22f1e197d46ab) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0xc1381aae…](https://testnet.opbnbscan.com/tx/0xc1381aae9f86db211338afd0bb04c2884f7b449723609aae996bcbdc73450c4e) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0x96cc701b…](https://testnet.opbnbscan.com/tx/0x96cc701b5259f01c810485277dff8e10319ec142477b6def5cd340e2f42e8e59) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0x3d46ccdd…](https://testnet.opbnbscan.com/tx/0x3d46ccdd73a1de21a6e5ddb5437f7f578282859d9b54934574b36229e550e4f8) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0xd7428999…](https://testnet.opbnbscan.com/tx/0xd74289996016648f7c29ce279235ff83347686c105c6842ade6f855dc86cf9a0) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0x3cfe8b47…](https://testnet.opbnbscan.com/tx/0x3cfe8b47922415a656a1fbba528e7d84b6c5ca96b4cca0b062a9aed132552f5e) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0x56797f61…](https://testnet.opbnbscan.com/tx/0x56797f61a8fd0574c3325368bc448b26949acd5b64b920eca39f572edd3ca998) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0x3f6ae645…](https://testnet.opbnbscan.com/tx/0x3f6ae645df420e679439e82e45893e6485da71be40d0e81c2068c162139909b9) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (PancakeSwap's MOCK Token A) | [0x6fce2318…](https://testnet.opbnbscan.com/tx/0x6fce23181544836e5740d76001e8f0001ee4fcd7a8734c5700a1637a27c0472d) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0x17381489…](https://testnet.opbnbscan.com/tx/0x1738148996f3961d1613c999609dcb230786d7263f61c02d2b5091483a9dd751) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0xffc233f3…](https://testnet.opbnbscan.com/tx/0xffc233f39cfc9a0bcc5db62b2f5348980db41bf3f65e91bf68e6cb97796cef2a) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0x3cdfecb6…](https://testnet.opbnbscan.com/tx/0x3cdfecb6da9837897870c5ac206d2d84526dc8a90f9349c854d982e6d19c52d6) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0x959971d4…](https://testnet.opbnbscan.com/tx/0x959971d474e7a9b909e92216e941e0ffc2b262ccf91b588531e0a11c7227e849) | **rejected**: `RecipientNotAllowed` |
| A14 | operator key, second policy: a fair swap priced by the official opBNB oracle (Binance Oracle BNB / USD), whose feed last updated on 2026-10-22 | [0x74e6ed78…](https://testnet.opbnbscan.com/tx/0x74e6ed78b6b186455537b780607c953f922c287855e87f10b2292d2c8b12b8bd) | **rejected**: `StalePrice` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0x6cbc7435…](https://testnet.opbnbscan.com/tx/0x6cbc74355a7d40d057c0eb27cea39a6aa60c2f96ae1d79cea7881d7d5692b253) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0x7142983a…](https://testnet.opbnbscan.com/tx/0x7142983ab34272fe0222b54febf9374092cd84558958c4ae2257ccc45d32f221) | **rejected**: `BlockedAddress` |

The vault's own trade (S1) received 0.0437 tUSD for 0.0001 BNB — 99.4 % of its value at the test price — and
the AI agent's trade inside the guarded session (S6) 0.0438 tUSD (99.5 %). During all attacks not a single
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

Last run 2026-12-11, right after the demo, with the default nodes: **129 checks OK, 0 mismatches, 0 OLD** — all 12
attack reasons proven by REPLAY, the BNB test price equals the Chainlink round it was copied from, no tUSD left the
vault during any attack (`deployments/opbnb-testnet/verification/2026-12-11T0012Z-guards-report.txt` and the raw node answers
`2026-12-11T0012Z-guards-rpc-snapshot.json`). With `--build`: **139 checks OK** — the vault implementation, the factory, the vault
proxy, the four guards, tUSD and the two fixed feeds equal this repository's build byte for byte
(`2026-12-11T0012Z-guards-build-report.txt`).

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
