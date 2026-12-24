# EPK Roadmap

This page is the **single source of truth** for what EPK is today and what comes next.
GitHub (README), DoraHacks and the IBITI Labs website must describe the same state as this page —
no older promises, no features that are not built yet presented as done.

Last updated: 2026-12-23.

## Where we are

| Component | Status |
|---|---|
| **EPK v2** — `EPKVault` | The main version of this repository: release **2.4.1**, on BSC Testnet and opBNB Testnet since 2026-12-23. EPK License (source-available), TypeScript SDK in `sdk/` (published on npm with the finished release). Not audited, not on mainnet. End-to-end demos anyone can re-check on both networks (`docs/TESTNET_V2.md`, `docs/TESTNET_OPBNB.md`, `docs/proof/`), plus the guard demos (`docs/TESTNET_GUARDS.md`, `docs/TESTNET_OPBNB_GUARDS.md`). |
| **EPK Watchtower** 1.2 | Automatic guardian (`watchtower/`, EPK License). Working on BSC Testnet and opBNB Testnet. On BSC Testnet (2026-12-23) it cancelled a change scheduled with the stolen admin key 3.6 seconds after it was mined, and an attempt to redirect the owner's cold wallet after 6.3 seconds. |

EPK v2 today:

- **One protected vault per customer** (permanent proxy address); funds and calls come from the customer's own vault.
- **Survives a compromised server / operator key / AI agent**: per-asset outflow limits on real balance changes, destination allowlist, signed batches, allowances that cannot outlive a batch, optional independent co-signer.
- **Agent sessions**: instant, short-lived sessions for AI agents, each with its own budget, only inside envelopes the owner approved through the timelock; one switch stops all sessions of an envelope.
- **Separate roles**: operator, admin, ≥ 2 guardians (can only stop), recovery key, session manager.
- **Tighten instantly, loosen only through a timelock** that guardians can veto; `panic()` stops everything.
- **Upgradeable without moving funds — only by the owner's decision**: registry of reviewed releases (7-day public delay), ≥ 2-day per-vault delay, guardian veto; nobody (including IBITI) can upgrade a vault for its owner. Both delays run in parallel (7 days, not 9), and public test networks use 5-minute delays with the same code. An urgent patch can skip the 7-day window with a security council's flag and then waits only the vault's own timelock, at least 1 hour on mainnet (fast track, [`FAST_TRACK_v2.md`](FAST_TRACK_v2.md)).
- **Quality**: 299 contract tests (plus 216 Watchtower and 37 SDK tests) incl. fuzz and stateful invariants (compromised operator, compromised admin, compromised session manager), seven security reviews of our own (the fifth attacked guards, Watchtower, SDK and website too; the sixth, December 2026, followed an outside report; the seventh was a full audit of our own before the independent one — [SECURITY_REVIEW_v2.md](SECURITY_REVIEW_v2.md)), Slither with every finding fixed or justified.

## Next milestones

| # | Milestone | What it delivers | Status |
|---|---|---|---|
| 1 | **Guard modules** | DEX Guard (swap recipient, token list, deadline and oracle-based slippage checks for V2/V3 routers), ThreatFeed V2 (shared blocklist; blocking instant, unblocking delayed), CompositeGuard — validators that plug into policies without changing the vault. Design (archived): [`NEXT_STAGE_v2.md`](https://github.com/VOVAN1980/ibiti-epk-core/blob/3a561b4ff5b80e3fe68c789521aee93dc9282617/docs/NEXT_STAGE_v2.md) | **built and tested**: attack, fuzz, invariant and fork tests ([`docs/GUARDS_v2.md`](GUARDS_v2.md)); **live on BSC Testnet on a separate demo vault** on release 2.4.1 — 11 attacks rejected on-chain, real PancakeSwap + Chainlink ([`docs/TESTNET_GUARDS.md`](TESTNET_GUARDS.md)); **on opBNB Testnet** too — 12 attacks rejected on the real PancakeSwap router, with a guard refusing the frozen official opBNB oracle ([`docs/TESTNET_OPBNB_GUARDS.md`](TESTNET_OPBNB_GUARDS.md)); not audited |
| 2 | **SDK v2** | TypeScript (viem): create vaults, sign batches and co-signatures, open sessions, schedule changes and upgrades, read limits and budgets | **built (preview, in this repository; on npm with the finished release)**: `@ibiti/epk-sdk` — vaults, batches, sessions, timelock, upgrades, guards, events, presets for BSC Testnet and opBNB Testnet, and the co-signer's approval of large payments (`coSignBatch`, 2026-11-18) ([INTEGRATION_v2.md](INTEGRATION_v2.md)) |
| 3 | **Watchtower** | Monitoring bot that acts as a guardian: vetoes unexpected scheduled changes, pauses on anomalies, alerts the owner | **working on testnet** (version 1.2; BSC Testnet, 2026-12-23: cancelled a stolen-key change 3.6 seconds after it was scheduled, and a stolen-key redirect of the owner's cold wallet after 6.3 seconds); several nodes compared with each other, Docker and systemd packages; alerts to Telegram and a signed webhook in English and Russian (per channel) with a daily heartbeat (2026-11-11), never delaying a cancel; next: always-on 24/7 hosting on two servers, e-mail / Discord / Slack alerts, owner-signed approvals |
| 4 | **Testnet end-to-end** | Public BSC testnet deployment: create vault → deposit → open agent session → allowed payment → blocked attack → upgrade through the timelock → `panic` → recovery, all on the same vault address | **done on testnet** on release 2.4.1 (2026-12-23): payment, attacks, panic, recovery, the Watchtower and the emergency evacuation on one vault ([`TESTNET_V2.md`](TESTNET_V2.md)); the same demo on **opBNB Testnet** ([`TESTNET_OPBNB.md`](TESTNET_OPBNB.md)); the opt-in upgrade at the same address through the SDK in 5 minutes on both networks ([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)) |
| 5 | **Publication** | Merge to `master`, release tag, updated README, DoraHacks page and IBITI Labs website describing exactly this state | **EPK 2.4.1 — Testnet** released on GitHub (2026-12-23, tag `v2.4.1-testnet`) with the IBITI Labs EPK License |
| 6 | **Emergency response** | Before any mainnet: (a) instant **evacuation** of a vault's funds to the owner's own cold wallet, registered long in advance (changing it is timelocked) — the admin, the recovery key or an optional evacuator may trigger it, nobody can redirect it; (b) a **fast track for critical security fixes**: a security council (a multisig) may make an already-proposed patch release usable at once; the vault's owner still opts in through the vault's own timelock and its guardians can veto — never one key alone. Design, threat model and attack tests first; (a) is drafted in [`EVACUATION_v2.md`](EVACUATION_v2.md). `EPKVault` is at the EIP-170 size limit, so new core code means moving logic into modules | (a) **on both test networks**: attack tests, then the main demo evacuated under attack ([`TESTNET_V2.md`](TESTNET_V2.md) steps E1–E5); an independent security review before any mainnet. (b) **on both test networks**, used for the first time for a real patch, release 2.4.1, on 2026-12-23 ([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md); design [`FAST_TRACK_v2.md`](FAST_TRACK_v2.md)): registries with a security council (a test key); on mainnet an urgent patch would reach a vault after the vault's own timelock, at least 1 hour, instead of about 7 days; on test networks everything takes about 5 minutes |
| 7 | **Independent audit** | Professional audit of the vault, sessions and upgrade path; public bug bounty | next; the version for it is 2.4.1 (tag [`v2.4.1-testnet`](https://github.com/VOVAN1980/ibiti-epk-core/releases/tag/v2.4.1-testnet)) |
| 8 | **Mainnet** | Only after the audit; commercial licenses for production use (EPK License, see `LICENSING.md`) | after the audit; the deployment is prepared and tested, never run ([`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md)) |

Later: ERC-4337 / ERC-7579 smart-account integration, agent identity (ERC-8004), multi-chain deployments, B2B API.

## Rules for every public update

1. GitHub, DoraHacks and the website describe the same version as this page.
2. "Done" means merged, tested and documented; "in development" and "planned" are labelled as such.
3. Nothing is described as audited or production-ready before the independent audit.
