# EPK v2 — Secure On-Chain Vaults for Autonomous AI Agents

<p align="center">
  <img src="docs/img/epk-logo.png" alt="EPK by IBITI Labs" width="180">
</p>

<p align="center"><b>Policy-enforced spending limits, isolated agent sessions, emergency controls and owner-controlled upgrades.</b></p>

<p align="center">
  <a href="https://vovan1980.github.io/ibiti-epk-core/">
    <img src="https://img.shields.io/badge/Live-Proof-0ea5e9?style=for-the-badge" alt="Live proof">
  </a>
  <a href="https://vovan1980.github.io/IBITILabs">
    <img src="https://img.shields.io/badge/IBITI-Labs-purple?style=for-the-badge" alt="IBITI Labs">
  </a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-2.4.2_testnet-informational?style=flat-square" alt="Version">
  <img src="https://img.shields.io/badge/solidity-0.8.24-363636?style=flat-square&logo=solidity" alt="Solidity">
  <img src="https://img.shields.io/badge/network-BSC_Testnet_%7C_opBNB_Testnet-F0B90B?style=flat-square&logo=bnbchain&logoColor=white" alt="Network">
  <img src="https://img.shields.io/badge/license-IBITI_EPK-orange?style=flat-square" alt="License">
  <a href="https://github.com/VOVAN1980/ibiti-epk-core/actions/workflows/ci.yml"><img src="https://github.com/VOVAN1980/ibiti-epk-core/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/VOVAN1980/ibiti-epk-core/actions/workflows/security.yml"><img src="https://github.com/VOVAN1980/ibiti-epk-core/actions/workflows/security.yml/badge.svg" alt="Security"></a>
</p>

---

> **Status: EPK 2.4.2 — testnet release on BSC Testnet and opBNB Testnet. Not independently audited, not on any mainnet; do not use it
> with real funds.** TypeScript SDK: [`sdk/`](sdk/) ·
> [developer guide](docs/INTEGRATION_v2.md)

EPK (Eternal Permission Kernel) by IBITI Labs gives every customer their own on-chain vault. AI
agents, trading bots and servers pay from it — but only within limits, only to addresses approved
in advance, and only through short-lived sessions. If an agent, the server or the operator key is
compromised, the attacker is still held to those limits and that allowlist and cannot quietly
change the rules: every loosening waits in a timelock that guardians — and the automatic
Watchtower — can cancel. What it does not cover is listed openly [below](#limits).

[Website](https://vovan1980.github.io/ibiti-epk-core/) ·
[Proof of Security](https://vovan1980.github.io/ibiti-epk-core/proof/) ·
[Testnet evidence](docs/TESTNET_V2.md) ·
[Roadmap](docs/ROADMAP.md) ·
[Pilot & licensing](https://vovan1980.github.io/ibiti-epk-core/pilot.html)

---

## Status

| Component | State |
|---|---|
| **EPK v2** — `EPKVault` | **Live on BSC Testnet and opBNB Testnet**: release 2.4.2 since 2026-12-24. The public factories create vaults on it, existing vaults opt in ([`docs/TESTNET_RELEASE.md`](docs/TESTNET_RELEASE.md)), and the full demos run on it on both networks ([`docs/TESTNET_V2.md`](docs/TESTNET_V2.md), [`docs/TESTNET_OPBNB.md`](docs/TESTNET_OPBNB.md)). Seven security reviews of our own, one of them with an outside report, the last one a full audit before the independent one; **not yet independently audited, not on mainnet**. EPK License (source-available). |
| **Guard modules** — DexGuard, ThreatFeed V2, CompositeGuard | Built and tested; live on separate demo vaults on BSC Testnet and opBNB Testnet ([docs/GUARDS_v2.md](docs/GUARDS_v2.md)). EPK License. |
| **TypeScript SDK** — `@ibiti/epk-sdk` | In this repository, testnet only; on npm with the finished release ([docs/INTEGRATION_v2.md](docs/INTEGRATION_v2.md)). EPK License. |
| **EPK Watchtower** 1.3 | Automatic guardian, working on BSC Testnet and opBNB Testnet; reads several nodes and compares them, runs under Docker or systemd ([watchtower/](watchtower/README.md)). EPK License. |

What comes next, and in which order, is in the [roadmap](docs/ROADMAP.md) — the single source of
truth for this README, the website and DoraHacks.

---

## Proven on BSC Testnet

One vault at one address from start to finish
([`0xDfa35ce3…4D711e`](https://testnet.bscscan.com/address/0xDfa35ce3B2d5C86cFD793Eb4Fd811ecaAD4D711e), EPKVault 2.4.2,
created through the public factory on 2026-12-24, 5-minute timelock), every step a real transaction:

| What happened | Result |
|---|---|
| The AI agent opens a session and pays the treasury 50 eUSD on its own | ✅ paid |
| 5 attacks: over budget, unknown destination, forbidden call, forged signature, not the agent | ❌ all rejected on-chain |
| A guardian calls `panic()` | everything stops in one transaction |
| Recovery: unpause through the timelock (5 minutes later), new agent session | ✅ service restored; the old session stays dead (`PolicyInactive`) |
| A **stolen admin key** schedules a new withdrawal address | 🛡 the Watchtower cancelled it **15 blocks (6.8 seconds) later**; executing it anyway was rejected (`UnknownOperation`) |
| The stolen admin key tries to **redirect the owner's cold wallet** to itself | 🛡 the Watchtower cancelled it **10 blocks (4.5 seconds) later**; executing it anyway was rejected (`UnknownOperation`) |
| A guardian tries to evacuate the vault | ❌ rejected (`NotEvacuator`) — guardians stop, they never move funds |
| **Emergency evacuation** by the owner's recovery key | ✅ all 9,940 eUSD moved to the cold wallet registered at setup, and the vault paused — in one transaction |

**9 of 9** attack transactions rejected · **0 eUSD** left the vault during the attacks; the only way out in an
emergency was the owner's own cold wallet.
Opt-in upgrades are shown live, the urgent way: release 2.4.2 is a security patch, the registry owner alone could not
make it usable at once, the security council's second key flagged it, and on both networks a vault then took it through
the SDK, after its own 5-minute timelock, at the same address with the same funds (on a mainnet: at least 1 hour) —
[`docs/TESTNET_RELEASE.md`](docs/TESTNET_RELEASE.md).

**The same on opBNB Testnet** (BNB Chain's layer 2, 2026-12-24): the same code and the same demo on a vault from opBNB's
public factory
([`0x12d1b094…aC640D`](https://testnet.opbnbscan.com/address/0x12d1b094F99Aa3F9f8215FEAF1489D96FCaC640D)) — 9 of 9 attacks
rejected, 0 eUSD moved by them; the Watchtower cancelled the stolen key's change 34 blocks (8.5 seconds) later
and the cold-wallet redirect 33 blocks (8.3 seconds) later; the evacuation moved all 9,940 eUSD to the cold
wallet — [`docs/TESTNET_OPBNB.md`](docs/TESTNET_OPBNB.md). The guard demo ran there too: on the real
PancakeSwap V2 router of opBNB, 12 of 12 attacks rejected, 0 tUSD moved by them; opBNB has no Chainlink feeds and its
official oracle (Binance Oracle) stopped updating on 2026-10-22, and a guard reading that frozen feed refused to
trade (`StalePrice`) — [`docs/TESTNET_OPBNB_GUARDS.md`](docs/TESTNET_OPBNB_GUARDS.md).

### Check it yourself

No need to trust this page. One command — Python 3 only, no Foundry, no keys, no packages —
re-checks every claim in [`deployments/bsc-testnet/epk-v2-evidence.json`](deployments/bsc-testnet/epk-v2-evidence.json)
against free public BSC Testnet nodes (it asks several in turn, because each forgets old history in its
own way): chain id, bytecode hashes, who sent what, emitted events, revert reasons, balances and
historical checkpoints.

```bash
python scripts/v2/verify_evidence.py                           # BSC Testnet
python scripts/v2/verify_evidence.py --network opbnb-testnet    # the same demo on opBNB Testnet
```

The report labels how each fact was proven (**STRICT** execution trace, **REPLAY**, **STATE** or
**EVENTS**) and never marks something as passed when no node asked can prove it any more. Details:
[docs/TESTNET_V2.md](docs/TESTNET_V2.md).

---

## How EPK v2 protects the money

- **One isolated vault per customer** (factory, CREATE2, permanent address) — nobody else's policy can reach your funds.
- **Separate roles**: operator signer, admin, ≥ 2 guardians (can only stop, never move funds), recovery key, session manager.
- **Outflow limits per asset**, measured on real balance changes (token bucket).
- **Two allowlists**: payees that may receive transfers, and contracts (a DEX router) that may take approvals or native value within a batch.
- **Signed batches**; token allowances can never outlive the batch that created them.
- **Optional independent co-signer** for large outflows.
- **Agent sessions**: AI agents get instant, short-lived sessions with their own budgets — only inside envelopes the owner approved through the timelock; one switch stops every session of an envelope.
- **Tighten instantly, loosen only through a timelock** that guardians can veto.
- **`panic()`**: one call pauses the vault and invalidates every policy, session and pending change (only the removal or replacement of a guardian and the recovery key's new admin stay: `cancel` stops those).
- **Emergency evacuation**: the admin, the recovery key or an optional evacuator moves every tracked asset at once — only to the cold wallet the owner registered in advance, never anywhere else; changing that wallet waits 3× the timelock (≥ 2 days on mainnet) and guardians can veto it ([design](docs/EVACUATION_v2.md)).
- **Upgrades only by the owner's decision**: registry of reviewed releases (7-day public window on mainnet, 5 minutes on test networks), ≥ 2-day per-vault timelock on mainnet, guardian veto; nobody — including IBITI — can upgrade a vault for its owner ([architecture](docs/EPK_V2_UPGRADE_ARCHITECTURE.md)). An urgent patch can skip the public window only with a security council's flag; each vault still opts in itself and waits its own timelock, at least 1 hour on mainnet ([fast track](docs/FAST_TRACK_v2.md)).

### Watchtower — the automatic guardian

[`watchtower/`](watchtower/README.md) watches the vault's timelock and holds a guardian key. It
knows which changes the owner actually planned; anything else scheduled on the vault is cancelled
automatically, and repeated surprises trigger `panic()`. A guardian can only stop — it can never
move funds.

```bash
python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json --dry-run   # decide only, send nothing
```

---

## Repository layout

| Path | What | License |
|---|---|---|
| `contracts/v2/` | `EPKVault`, `EPKVaultFactory` (with the proxy), `EPKRegistry`, interfaces; `guards/`: DexGuard, ThreatFeedGuard, CompositeGuard | EPK License |
| `test/v2/` | v2 tests: unit, sessions, upgrades, reentrancy, fuzz and stateful invariants | EPK License |
| `scripts/v2/` | testnet deployment and demo scripts, evidence verifier, upgrade preflight | EPK License |
| `watchtower/` | automatic guardian and its tests | EPK License |
| `deployments/bsc-testnet/`, `deployments/opbnb-testnet/` | evidence: addresses, transactions, saved traces, verification reports | EPK License |
| `docs/` | specifications, security review, roadmap; the website (GitHub Pages) | EPK License |
| `sdk/` | TypeScript SDK `@ibiti/epk-sdk` | EPK License |

## Build and test

Requirements: [Foundry](https://book.getfoundry.sh/) and Python 3.

```bash
forge build
forge test                                               # 299 contract tests (3 of them fork a live network and need an RPC)
python -m unittest discover -s watchtower -p "test_*.py" # 216 Watchtower tests, no public network
```

Every pull request and every push to `master` runs the tests in [CI](.github/workflows/ci.yml) and
Slither in the [security workflow](.github/workflows/security.yml). Every Slither finding is fixed or
justified in [docs/SLITHER_TRIAGE.md](docs/SLITHER_TRIAGE.md).

## Documentation

- [Specification — EPK v2 (EPKVault)](docs/SPEC_v2.md)
- [Upgrade architecture](docs/EPK_V2_UPGRADE_ARCHITECTURE.md)
- [Internal security review](docs/SECURITY_REVIEW_v2.md) · [Slither triage](docs/SLITHER_TRIAGE.md) · [Fast track for urgent fixes](docs/FAST_TRACK_v2.md)
- [Developer guide — integrate EPK v2 with the TypeScript SDK](docs/INTEGRATION_v2.md)
- [BSC Testnet demo and evidence](docs/TESTNET_V2.md) · [guard demo](docs/TESTNET_GUARDS.md) · [release 2.4.2](docs/TESTNET_RELEASE.md)
- [opBNB Testnet demo and evidence](docs/TESTNET_OPBNB.md) · [guard demo on opBNB](docs/TESTNET_OPBNB_GUARDS.md)
- [Guard modules](docs/GUARDS_v2.md)
- [Roadmap](docs/ROADMAP.md)

---

## Limits

EPK v2 narrows what a compromised key can do; it does not make loss impossible. In particular:

- Inside its limits, a compromised operator or agent can still spend, and only to allowlisted addresses: at most the
  limit at once, up to twice the limit within the first window (it refills all the time), about the limit per window
  after that. Choose half of what you can afford to lose.
- If the admin key is stolen and no guardian vetoes in time, a timelocked change goes through after
  the delay. Guardians and the Watchtower must run on independent infrastructure.
- Calls other than plain token transfers and approvals are not inspected inside their arguments —
  allowlist swaps, lending or bridges only together with a validator that checks them.

The full list is in the [internal security review, §3](docs/SECURITY_REVIEW_v2.md#3-residual-risks-and-design-limitations).

## Security

EPK v2 has **not** been independently audited yet; do not use it to protect real funds. Please
report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

Configuration lives in `.env` (copy `.env.example`); `.env` is git-ignored — **never commit real keys**.

## License

The whole repository — contracts, tests, scripts, the Watchtower, the SDK, documentation, the website and
the testnet evidence — is under the **IBITI Labs EPK License 1.0** ([LICENSE](LICENSE)); third-party
libraries in `lib/` keep their own licenses. EPK is not open source and does not become open source by itself.

- **Free:** read, study and audit it; run and test it on local chains and public test networks; report
  vulnerabilities; help develop it with issues and pull requests.
- **Only with IBITI Labs (written permission):** hackathons, competitions and grant programmes — nobody
  takes EPK into a competition without us; joint development; anything with real assets or on a main
  network; any commercial use.

Details: [LICENSING.md](LICENSING.md) · info@ibiticoin.com
