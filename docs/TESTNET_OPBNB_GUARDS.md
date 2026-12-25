# EPK guard demo — opBNB Testnet

Goal: the guard demo of BSC Testnet ([`TESTNET_GUARDS.md`](TESTNET_GUARDS.md)) on **opBNB**, BNB Chain's layer 2:
**DexGuard**, **ThreatFeed V2** and **CompositeGuard** protect a vault's trades — for an ordinary trading policy and
for autonomous AI-agent sessions — on the **real PancakeSwap V2 router** of opBNB Testnet (chainId 5611).

Status: **done on 2026-12-24**, on an EPKVault **2.4.2** created through the **public 2.4.2
factory of opBNB Testnet** (SDK `networks.opbnbTestnet.epk.factory`, the stack of [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)),
with the clocks of public test networks: the vault's timelock for loosening its settings is 5 minutes (production:
at least 1 hour). The guards are deployed from this repository's code. Testnet only, test funds only,
**not audited**. The main opBNB demo vault is a separate vault.

What this proves: the listed attacks were rejected on-chain in these scenarios, and allowed trades went through
at fair prices. It is **not** a guarantee that no other attack exists — see [`GUARDS_v2.md`](GUARDS_v2.md) §2 for
what the guards do not cover.

## Prices on opBNB: no Chainlink, and the official oracle is frozen

- **Chainlink has no price feeds on opBNB** (its list of data-feed networks has none). So the guard reads a
  **fixed test price for BNB: $462.74**, the answer of round 36893488147419198012 of Chainlink BNB / USD on BSC Testnet
  (`0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526`), copied when the demo was deployed. The check below asks a BSC Testnet node for that round
  and compares. A fixed price is enough for a run of a few minutes; it is not a price source for real use.
- **tUSD** is the demo's own test stablecoin with a fixed $1 feed. The demo admin created a tUSD/WBNB pool on
  the real PancakeSwap V2 router at the BNB test price (0.03 BNB + 13.88 tUSD). Anyone can trade with that pool
  and move its price; only the admin can mint tUSD. So before trading the script checks the pool against the test
  price and, if it is more than 0.1 % away, the admin trades it back (on this run it was at the price).
- **The official opBNB oracle is frozen.** Binance Oracle publishes BNB / USD on opBNB Testnet (feed adapter
  `0x73110e…2419`; its documentation says the testnet feeds update every 24 hours). Its last update was on
  **2026-10-22 14:31 UTC at $732.37** — 63 days before this run and **58 % above** the Chainlink
  price. A second DexGuard with the same rules reads that feed (with 2 days of tolerance) and guards a second
  trading policy of the same operator key: step **A14** shows the guard refusing to trade on a stale price
  (`StalePrice`) instead of trading at a price 58 % off.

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
| EPKVault 2.4.2 implementation (the current public release) | [0x76F4A114c50092e1022473eF6c6da15c8c6723B1](https://testnet.opbnbscan.com/address/0x76F4A114c50092e1022473eF6c6da15c8c6723B1) |
| EPKRegistry of the public stack (5-minute test-network release window) | [0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd](https://testnet.opbnbscan.com/address/0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd) |
| EPKVaultFactory for 2.4.2 — the SDK's public factory | [0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF](https://testnet.opbnbscan.com/address/0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF) |
| EPKVault 2.4.2 guard demo vault (proxy) | [0x7EfdBCaCC113E7F2887A718Ac20dbf2Be5CbBb1B](https://testnet.opbnbscan.com/address/0x7EfdBCaCC113E7F2887A718Ac20dbf2Be5CbBb1B) |
| DexGuard (with the 2026-11-08 fixes) | [0x6eDb1D6F7977F76376efeD1636783F4c4A475874](https://testnet.opbnbscan.com/address/0x6eDb1D6F7977F76376efeD1636783F4c4A475874) |
| ThreatFeed V2 (ThreatFeedGuard) | [0xC1F7cA79ff3f4309537Db9e8a22860e84C57A848](https://testnet.opbnbscan.com/address/0xC1F7cA79ff3f4309537Db9e8a22860e84C57A848) |
| CompositeGuard (ThreatFeed V2 + DexGuard) | [0x251B9939A2F9A5dA21F212De54d7CF127196bFe0](https://testnet.opbnbscan.com/address/0x251B9939A2F9A5dA21F212De54d7CF127196bFe0) |
| DexGuard on the official opBNB oracle (Binance Oracle BNB / USD), same rules | [0x30B9761A7843594870aaF13FB1Fdc31d52D8743a](https://testnet.opbnbscan.com/address/0x30B9761A7843594870aaF13FB1Fdc31d52D8743a) |
| tUSD — the guard demo's test stablecoin (only the demo admin can mint) | [0x65951ADB8861250c2f1846C0E6EE7cD405F37697](https://testnet.opbnbscan.com/address/0x65951ADB8861250c2f1846C0E6EE7cD405F37697) |
| fixed $1 test feed for tUSD | [0x9e12E5071Ed3DACA20a5D196793B9a85B73Cc1D6](https://testnet.opbnbscan.com/address/0x9e12E5071Ed3DACA20a5D196793B9a85B73Cc1D6) |
| fixed BNB / USD test price, $462.74: copied from Chainlink BNB / USD on BSC Testnet (opBNB has no Chainlink feeds) | [0x53F55Eed509b5Cfe42bf1d3f43967cd03394fb75](https://testnet.opbnbscan.com/address/0x53F55Eed509b5Cfe42bf1d3f43967cd03394fb75) |
| PancakeSwap V2 router (opBNB Testnet, not ours) | [0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4](https://testnet.opbnbscan.com/address/0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4) |
| PancakeSwap tUSD/WBNB pool, created by the demo admin at the test BNB price | [0x015e031356f285aeec188ef719f54d965fb67382](https://testnet.opbnbscan.com/address/0x015e031356f285aeec188ef719f54d965fb67382) |
| Binance Oracle BNB / USD feed adapter (opBNB Testnet, not ours) | [0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419](https://testnet.opbnbscan.com/address/0x73110e8602930f01bb584Bc683C5Aa2Fb4D42419) |

## What happened

| # | What | Transaction | Result |
|---|---|---|---|
| D1 | admin creates a tUSD/WBNB pool on PancakeSwap at the test BNB price (0.03 BNB + 13.8821127498 tUSD) | [0xcf1c7462…](https://testnet.opbnbscan.com/tx/0xcf1c746277cddce41a58c18fa1b1a96f246d5b5cf6d4be025e27df7d537f0acb) | success |
| D2 | admin creates a new EPKVault 2.4.2 through the PUBLIC 2.4.2 factory (5-minute test-network upgrade clocks) | [0x50424d9f…](https://testnet.opbnbscan.com/tx/0x50424d9f2e77f8edae8f389ad65ecd90388efe86ff0276dd774798060e30dd54) | success |
| D3 | trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard | [0xc3733eb1…](https://testnet.opbnbscan.com/tx/0xc3733eb10848bd5879f7a6785ffebfbc59d9db949480f1a9ebe3cced12907eb2) | success |
| D3b | a second trading policy for the operator key, guarded by the same DEX rules priced by the official opBNB oracle (Binance Oracle BNB / USD) | [0xf2795bd1…](https://testnet.opbnbscan.com/tx/0xf2795bd1ff54c59160021666e81d8eb4a2cdb6b645643fb8ce572923927123cb) | success |
| D4 | agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose) | [0x3fcb9b70…](https://testnet.opbnbscan.com/tx/0x3fcb9b7009bd7aa6ebefe47b08ad3dd8fb1ea6d2e4b3aed76dddf8c8f87683b4) | success |
| D5 | setup finished: from now on every loosening needs the 5-minute timelock | [0xd6d8da8c…](https://testnet.opbnbscan.com/tx/0xd6d8da8ca8936c61118c0466747bb36f5a1905f48a3b61c443b17821e4ab708c) | success |
| S1 | operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault | [0xf3468970…](https://testnet.opbnbscan.com/tx/0xf3468970b8ba79ff1df9b9e24bfde9467c22c2cacc283613c681305423aede0d) | success |
| S2 | operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset) | [0x693caf23…](https://testnet.opbnbscan.com/tx/0x693caf23cb3dc3230fd2b7af14c14bbf5822da89012da700a119270a762123cc) | success |
| S3 | operator: vault pays the supplier 1 tUSD (plain payments pass the guards) | [0xdb6193cf…](https://testnet.opbnbscan.com/tx/0xdb6193cfd21328ea0d8b9ba0f939503b3e59518b32a2ce3a17045b0945f04ca7) | success |
| S4 | session manager opens an AI-agent session in the GUARDED envelope 1 | [0xbcc886e7…](https://testnet.opbnbscan.com/tx/0xbcc886e7c06f52a1cc9c96a14bbd56c8e04f9ec92447e116055e9621a73024d6) | success |
| S5 | session manager opens an AI-agent session in the UNGUARDED envelope 2 | [0x22b69873…](https://testnet.opbnbscan.com/tx/0x22b698731c6bc21a02b78bf53ea214467caac799069f6bfe69f0cf98678e08be) | success |
| S6 | AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session | [0x5331aef2…](https://testnet.opbnbscan.com/tx/0x5331aef2235e09223afa6dc9045175081bd5bb6817952fa8862b4121dd327ba0) | success |
| A1 | operator key signs a swap whose output goes to the attacker | [0x94cc2bc2…](https://testnet.opbnbscan.com/tx/0x94cc2bc29025d526be7aab38777a78a9c26ef66f6da5ac8830c1c4da9210a01a) | **rejected**: `RecipientNotVault` |
| A2 | operator key signs a swap that accepts any price (minimum out = 1) | [0x77628055…](https://testnet.opbnbscan.com/tx/0x77628055961fcaf917f9d0ea02a3b9b0e293026c48cec0b3a76e2e83e38ded88) | **rejected**: `PriceTooLow` |
| A4 | operator key uses an unsupported router function (fee-on-transfer variant) | [0xa9ba3018…](https://testnet.opbnbscan.com/tx/0xa9ba30187e8355664b756aecf20ca5a02894c10c4e152752646991a1caf3c0d5) | **rejected**: `UnsupportedCall` |
| A5 | operator key signs a swap valid for 2 days (to run later at a worse price) | [0x07aaa1e0…](https://testnet.opbnbscan.com/tx/0x07aaa1e0431db0f542c453a5e9cc3dae7d071d1a25b7644d4c949bb06e8fc167) | **rejected**: `BadDeadline` |
| A6 | operator key approves a non-router (the supplier) to pull tUSD | [0x3b36f538…](https://testnet.opbnbscan.com/tx/0x3b36f538f1178c7cfab0452df194b8131fd72a047533e0e2f2508c643b103f21) | **rejected**: `ApproveToNonRouter` |
| A7 | operator key swaps into a token that is not on the guard's list (PancakeSwap's MOCK Token A) | [0x55b84f49…](https://testnet.opbnbscan.com/tx/0x55b84f492cc77e8deed12913475570775904b25ede4d3cb58cd57c9dd5d6e359) | **rejected**: `TokenNotAllowed` |
| A8 | AI agent (guarded session) sends a swap's output to the attacker | [0xfaeabf39…](https://testnet.opbnbscan.com/tx/0xfaeabf394cbc95d494aedbbb3a24f43743eb2f57c0dc90026e8023880da25626) | **rejected**: `RecipientNotVault` |
| A9 | AI agent uses the UNGUARDED session to call the router — the other path | [0x745edb00…](https://testnet.opbnbscan.com/tx/0x745edb000099d057b276c3ce8f5fa8bf733209da1d34fefa1e09d3f56c1628c1) | **rejected**: `GuardRequired` |
| A10 | admin key tries to remove the session guard without the timelock | [0x68c17dd2…](https://testnet.opbnbscan.com/tx/0x68c17dd25634b4d3b138494e03ab5209fa7c76c1c71b5c6eb1ff349f40dc057a) | **rejected**: `NotTimelocked` |
| A11 | operator key parks 1 tUSD at the router, where anyone could sweep it | [0x497e9e2d…](https://testnet.opbnbscan.com/tx/0x497e9e2d8f033e2714393e27a7bd5fa76cc62ae419651bcd89b16a22196aa370) | **rejected**: `DestinationNotAllowed` |
| A14 | operator key, second policy: a fair swap priced by the official opBNB oracle (Binance Oracle BNB / USD), whose feed last updated on 2026-10-22 | [0x68e68a05…](https://testnet.opbnbscan.com/tx/0x68e68a050e9dc7ff317058c4083d9e7986f57f7e20c289998e043f3cd0031e35) | **rejected**: `StalePrice` |
| A12 | ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly | [0x38bdef14…](https://testnet.opbnbscan.com/tx/0x38bdef14ca0c3f8a7fb3e4925874d13066b51f90266a5c46e3acfb15a9641e63) | success |
| A13 | after the block: operator key tries to pay the supplier again | [0xa62d56b9…](https://testnet.opbnbscan.com/tx/0xa62d56b9934baedfb8bd851a0929f9847907dc7ee9d10b2a308764ac6d04d160) | **rejected**: `BlockedAddress` |

The vault's own trade (S1) received 0.0460 tUSD for 0.0001 BNB — 99.4 % of its value at the test price — and
the AI agent's trade inside the guarded session (S6) 0.0460 tUSD (99.5 %). During all attacks not a single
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

Since December 2026 no free opBNB node keeps old state for more than about 30 seconds, so the answers a replay needs were read from
the public nodes within seconds of every transaction and stored
(`deployments/opbnb-testnet/verification/2026-12-24-recorded-state.json`). Against that record, with `--build`:
**145 checks OK, 0 mismatches, 0 OLD** — all 12 attack reasons proven by REPLAY, the BNB test price equals the Chainlink round it
was copied from, no tUSD left the vault during any attack, and the vault implementation, the factory, the vault proxy, the four
guards, tUSD and the two fixed feeds equal this repository's build byte for byte (`2026-12-24-guards-build-report.txt` next to it).
With the default nodes today: **105 checks OK, 0 mismatches, 12 OLD** (`2026-12-24-guards-report.txt`): only the *reasons* of the 12
rejections need an archive node, that they were rejected is still checked live.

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
