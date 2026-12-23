# EPK demo — BSC Testnet

Goal: prove on a real chain that the whole lifecycle of an EPK vault works: an AI agent pays on its own within
its limits, attacks are rejected, a guardian stops everything at once, the owner recovers through the timelock,
a stolen admin key is stopped by the Watchtower, and in an emergency the owner moves everything to the cold
wallet registered in advance — while an attempt to redirect that cold wallet with the stolen key is cancelled.
Network: BSC Testnet (chainId 97). Explorer: https://testnet.bscscan.com

Status: **done on 2026-12-23**, on an EPKVault **2.4.1** created through the **public 2.4.1 factory** (SDK
`networks.bscTestnet.epk.factory`; its registry has a security council — [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)). On public test networks the same code runs with minute-scale clocks
(`contracts/v2/EPKChains.sol`): a new release is usable after a 5-minute public window, a vault upgrades
5 minutes after scheduling, and a vault's own timelock may be as short as 5 minutes (production: 7 days, at
least 2 days and at least 1 hour). This vault's timelock — for unpausing after a panic and for every loosening
change — is 5 minutes; a change of the cold wallet waits three times as long (production: at least 2 days).
Testnet only, test token only, **not audited**.

## Roles (testnet keys in the local `.env`, never committed)

| Role | Who |
|---|---|
| Vault admin, treasury | `PRIVATE_KEY` (owner account) |
| Guardians (2); guardian 2 is also the Watchtower's key | `V2_GUARDIAN1_PRIVATE_KEY`, `V2_GUARDIAN2_PRIVATE_KEY` |
| Session manager | `V2_SESSION_MANAGER_PRIVATE_KEY` |
| Recovery key (may also evacuate) | `V2_RECOVERY_PRIVATE_KEY` |
| AI agent (signs and submits its own batches) | `V2_AGENT_PRIVATE_KEY` |
| The owner's cold wallet (registered at setup; it only receives) | the address of `V21_INTEGRATOR_PRIVATE_KEY` |

Vault limits: 1,000 eUSD for the whole vault and 100 eUSD for each agent session, both refilled steadily over a day
([what that means](SPEC_v2.md)), and the owner's treasury is the only allowed destination. Timelock delay 5 minutes.

## How it was run

Run from the repo root (Foundry loads `.env`; `$BSC_RPC_URL` comes from it). `deployments/bsc-testnet/epk-v2.json`
points the demo at the public 2.4.1 stack. The BSC Testnet nodes refuse transactions with a priority
fee below 0.1 gwei, and Foundry's own estimate can be lower, so every `forge script` below also got
`--legacy --with-gas-price 1gwei` and every `python` step ran with `ETH_GAS_PRICE=1000000000 ETH_PRIORITY_GAS_PRICE=1000000000`.
With these variables `demo_attacks.py`'s local pre-check could not simulate the attacks (it names the error it
expects before sending), so the error of each rejected attack in its results file was taken from that
transaction's execution trace, saved right after sending — the same traces the checker below reads.

| # | Command | What it proves |
|---|---|---|
| 1 | `V2_DELAY=300 forge script scripts/v2/SetupDemoVault.s.sol:SetupDemoVault --rpc-url $BSC_RPC_URL --broadcast` | a vault created through the public factory and configured, the owner's cold wallet registered; 10,000 eUSD in it |
| 2 | `forge script scripts/v2/DemoSession.s.sol:DemoSession --rpc-url $BSC_RPC_URL --broadcast` | an instant agent session; the agent pays 50 eUSD on its own |
| 3 | `python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-v2-attacks.json` | 5 attacks rejected on-chain, each with its execution trace saved |
| 4 | `forge script scripts/v2/DemoPanic.s.sol:DemoPanic --sig "panicAndScheduleUnpause()" --rpc-url $BSC_RPC_URL --broadcast` | a guardian stops everything at once; unpausing goes through the timelock |
| 5 | five minutes later: `forge script scripts/v2/DemoPanic.s.sol:DemoPanic --sig "recover()" --rpc-url $BSC_RPC_URL --broadcast`, then `python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-v2-after-panic.json` | service restored with a new session; the pre-panic session stays dead |
| 6 | `python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json` running, then `forge script scripts/v2/DemoStolenKey.s.sol:DemoStolenKey --rpc-url $BSC_RPC_URL --broadcast` and `python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-v2-stolen-key.json` | a change scheduled with the stolen admin key is cancelled by the Watchtower; executing it anyway is rejected |
| 7 | Watchtower still running: `forge script scripts/v2/DemoEvacuation.s.sol:DemoEvacuation --sig "redirect()" --rpc-url $BSC_RPC_URL --broadcast`, then `python scripts/v2/demo_attacks.py deployments/bsc-testnet/epk-v2-evacuation.json` | the stolen admin key tries to point the cold wallet at itself: the Watchtower cancels it, executing it anyway is rejected, and a guardian cannot evacuate |
| 8 | `forge script scripts/v2/DemoEvacuation.s.sol:DemoEvacuation --sig "evacuate()" --rpc-url $BSC_RPC_URL --broadcast` | the recovery key moves everything to the cold wallet registered at setup, and the vault is paused |
| 9 | `python scripts/v2/build_demo_evidence.py` | writes `deployments/bsc-testnet/epk-v2-evidence.json` from the receipts and the vault's state |

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.1 implementation | [0x6Fd530e72590f8860D5c66F95597E3685Ef65E65](https://testnet.bscscan.com/address/0x6Fd530e72590f8860D5c66F95597E3685Ef65E65) |
| EPKVaultEmergency — the 2.4.1 release's emergency module, deployed by the implementation | [0x44B6465Db80725c5f93Bc65D9089Ec9Da3B42dc2](https://testnet.bscscan.com/address/0x44B6465Db80725c5f93Bc65D9089Ec9Da3B42dc2) |
| EPKRegistry with a security council (5-minute test-network release window) | [0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138](https://testnet.bscscan.com/address/0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138) |
| EPKVaultFactory for 2.4.1 — the SDK's public factory | [0x251B9939A2F9A5dA21F212De54d7CF127196bFe0](https://testnet.bscscan.com/address/0x251B9939A2F9A5dA21F212De54d7CF127196bFe0) |
| EPK Demo USD (eUSD) test token | [0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b](https://testnet.bscscan.com/address/0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b) |
| Demo vault (customer proxy) | [0x38bcCfD7C68feaC3440d28600A5Ec61378a4e1ec](https://testnet.bscscan.com/address/0x38bcCfD7C68feaC3440d28600A5Ec61378a4e1ec) |

Roles of the vault: admin/treasury `0xA2BD166173925E5b8E640f091b0f3bEcBbBE15f8`, guardians `0xcD3951cDfaB38c628a7396812c78C7F3d7C35f70` and `0xD1e73f683515D4A7a26D06AD6b0c64C62d4C7Fa0`,
recovery `0x858CD2931f1b4aFd83b4ef4f2b2cC6EA964AB41C`, session manager `0xbb99385fcf813F59d86d53F454755D48D019f862`, agent `0xcC3b10e3FcBFc15a0B7942B6f06A7c5efB3fde16`, the owner's cold
wallet `0x85d4f59F0466eD56D0E7567B3e4ed100e61b3289`.

## Transactions

| Step | What | Tx | Result |
|---|---|---|---|
| 1 | admin creates the demo vault through the public 2.4.1 factory (5-minute timelock, the owner's cold wallet registered) | [0x417fdd6a…](https://testnet.bscscan.com/tx/0x417fdd6aa8fc460ec7883782903cb8710cd37bd64f4bb366b31a6517104cea03) | success |
| 2 | setup finalized: 1,000 eUSD/day vault limit, 100 eUSD/day per agent session, only the treasury allowed | [0xfdf14ff1…](https://testnet.bscscan.com/tx/0xfdf14ff1c309e6adc9c362939d4a6d4554a40a4ad88580311062d6e7e10c4c31) | success |
| 3a | session manager opens an AI-agent session (3 days) | [0x61c8cdf0…](https://testnet.bscscan.com/tx/0x61c8cdf0e86ae36b96c1b62a1b9dcd32c9f5463029acd8fb9a28141450170cf8) | success |
| 3b | the agent pays 50 eUSD to the treasury on its own | [0xa9d1d1df…](https://testnet.bscscan.com/tx/0xa9d1d1dfd7fe746e9664bc6256ef1395e1dcc87902b7e502f5ac31a34a8137a2) | success |
| 4a | agent pays 60 eUSD with 50 left in its budget | [0x034c0af9…](https://testnet.bscscan.com/tx/0x034c0af9b219040ba477069d563ab442ff4f35844f08f3bc403a682acba29123) | **rejected**: `BudgetExceeded` |
| 4b | agent pays to a non-allowlisted address | [0x60940a25…](https://testnet.bscscan.com/tx/0x60940a25983ff9b4abaaf8cca2e5e1963552a2b97e423b9f1735f71b04b93be2) | **rejected**: `DestinationNotAllowed` |
| 4c | agent calls approve (not in its envelope) | [0x177c3a3d…](https://testnet.bscscan.com/tx/0x177c3a3d75d9266067e1fca09351689b3fb4688d83e268492b6651951d5783dc) | **rejected**: `CallNotAllowed` |
| 4d | batch signed by a key that is not the session key | [0x1592364e…](https://testnet.bscscan.com/tx/0x1592364ef03b96831b4899e88bbd2d9e9177d9d79a98542eafb4b4cab140fd63) | **rejected**: `BadSignature` |
| 4e | a stranger submits the agent's valid signature | [0xb0d8d493…](https://testnet.bscscan.com/tx/0xb0d8d493e6ca098612a53c6fca1a5120ac65be7764d574eeecd5696fab3232c6) | **rejected**: `AgentNotAllowed` |
| 5a | a guardian presses panic: everything stops at once | [0xe847ca83…](https://testnet.bscscan.com/tx/0xe847ca8393d9cd3ecd5b4d4c5c498619d241c036af954cba23fe0a45f8b1c5a3) | success |
| 5b | admin schedules unpause through the timelock (5 minutes on test networks) | [0xa292a854…](https://testnet.bscscan.com/tx/0xa292a854bf864c8ce1c9aa724d33846fe3dd15bee7ce95c263428f2e921de7c2) | success |
| 6a | admin executes the timelocked unpause (5 minutes after the panic) | [0x09da7f66…](https://testnet.bscscan.com/tx/0x09da7f66c34f4311ba87cf263a14444f7c82d16a72c4949a89dad34c0fdc6459) | success |
| 6b | session manager opens a new agent session | [0x5d63e57c…](https://testnet.bscscan.com/tx/0x5d63e57cb82f3e719cab38ba2b8b98217bbc4f498afd4d4b9e8526bf0ee4d2b1) | success |
| 6c | the agent pays 10 eUSD through the new session | [0x86df0eed…](https://testnet.bscscan.com/tx/0x86df0eedd88ade535b2f16fd112ae9ce84af9e17d3249a0e982ae1bad26a3e58) | success |
| 6f | the agent tries to pay through the old (pre-panic) session | [0x146ab16c…](https://testnet.bscscan.com/tx/0x146ab16ce704b0956b760e2f4dfaf51dcc7f8496d3fdf9d0fc7b1d38d29a18e4) | **rejected**: `PolicyInactive` |
| W1 | attacker with the stolen admin key schedules addDestination(0xBAD1) | [0x68de7de5…](https://testnet.bscscan.com/tx/0x68de7de5123cfcfd379b99cadcf8c380944c3058bc61307a915e37b327dd3c72) | success |
| W2 | the Watchtower (guardian2 key) cancels it, 8 blocks later | [0x2abd0397…](https://testnet.bscscan.com/tx/0x2abd0397fce7016f767a2dc3808b04f913b896acd12e750056b27f41d4d14272) | success |
| W3 | attacker tries to execute the change anyway | [0x43ccf3f8…](https://testnet.bscscan.com/tx/0x43ccf3f8a8136eed5287b8b01ea820d52425a1bbea549b9e0ac85ea35e544978) | **rejected**: `UnknownOperation` |
| E1 | attacker with the stolen admin key schedules setColdWallet(0xBAD2) — so that an evacuation would pay them | [0x4bbad7e5…](https://testnet.bscscan.com/tx/0x4bbad7e5a9608a2c7ac0c571f2287911b887d832c6671aa672046137246eea1c) | success |
| E2 | the Watchtower (guardian2 key) cancels it, 14 blocks later | [0xb414de7d…](https://testnet.bscscan.com/tx/0xb414de7da763ea5e24ee6ea219b02769fecbea03bb03c69e21d7fe955d173457) | success |
| E3 | attacker tries to execute the cold-wallet change anyway | [0x6ff58a92…](https://testnet.bscscan.com/tx/0x6ff58a92a4f44ed1d3ae41df066ab39a3ccc6dd7ca53026cdbba843be707f252) | **rejected**: `UnknownOperation` |
| E4 | a guardian tries to evacuate — guardians stop, they never move funds | [0xe898aea7…](https://testnet.bscscan.com/tx/0xe898aea7ffad71e17eea7dd6b4930df6617397c64b53138cd716f38a917cd407) | **rejected**: `NotEvacuator` |
| E5 | the owner's recovery key evacuates everything to the cold wallet registered at setup (and pauses the vault) | [0x3b0f1e6c…](https://testnet.bscscan.com/tx/0x3b0f1e6c1a3cd31d6125971a6cc668a8314e59b9f61252ef42f96027e732df46) | success |

Not a single eUSD left the vault during any attack: 10,000 eUSD funded, minus the agent's own 50 and
10 eUSD payments to the treasury = 9,940 eUSD. `0xBAD1` never became an allowed destination. Then the
evacuation moved all 9,940 eUSD to the owner's cold wallet — the one registered at setup; `0xBAD2`
never became the cold wallet — and paused the vault (0 eUSD left in it).

## Check it yourself

No need to trust this page. The same claims are written in machine-readable form in
`deployments/bsc-testnet/epk-v2-evidence.json`, and one command (Python 3 only — no Foundry, no keys, no
packages) checks every one of them against free public BSC Testnet nodes:

```bash
python scripts/v2/verify_evidence.py            # add --build after `forge build` to compare bytecode with this repository's source
```

| What | How it is checked |
|---|---|
| Network | `chainId` must be 97 |
| This page = the evidence file | both list exactly the same transactions and contracts |
| Code | every contract has code and its keccak256 hash equals the recorded one; the implementation must match the hash **pinned in the registry**; the vault's EIP-1967 slot must point to it; with `--build` the implementation, its emergency module, the factory and the vault proxy must equal this repository's compiled bytecode, and every address a constructor wrote into it must be a contract of the evidence |
| Who did what | every transaction was sent by the claimed role to the claimed contract |
| Successful steps | the claimed events were emitted by the claimed contract, with the claimed indexed values and amounts (e.g. `Transfer` of exactly 50 eUSD from the vault to the treasury, or of all 9,940 eUSD to the cold wallet) |
| Rejected steps | failed by revert, not by running out of gas, and the claimed custom error is proven — **STRICT**: read from the execution trace of that exact transaction, saved in `deployments/bsc-testnet/traces/` right after sending (its sender, target and input must match the transaction); **REPLAY** when no trace exists: the same transaction replayed against the state right before its block |
| Money | for each attack window, the vault balance before the first attack equals the balance after the last one |
| History | fixed block-number checkpoints (paused, implementation, balance, limits left). **STATE** = read from a node's historical state; when no node asked keeps it, **EVENTS** = derived from event logs of one node whose logs contain every event of the evidence transactions. A value that cannot be checked any more is reported as **OLD** — never as passed |

**How long history lasts.** Every free public node forgets old history, each in its own way (tested
2026-11-08):

| Node | Old transactions and receipts | Old state (checkpoints, replays) | Old event logs |
|---|---|---|---|
| `bsc-testnet.bnbchain.org` (BNB Chain's own) | yes | no (latest blocks only) | refused ("limit exceeded") |
| `97.rpc.thirdweb.com` | yes | yes (archive) | yes, 1,000 blocks per request; strict rate limit |
| `bsc-testnet-rpc.publicnode.com` | about the last day only | about the last hour | silently empty for old blocks |

So the script (and the proof pages) ask several nodes, in this order: every request goes to the first node, and
the next one is asked only when a node has no answer — a transaction it no longer returns, state it has pruned,
a request it refuses, or no response; a revert is an answer and is never retried elsewhere. `--rpc-url A,B`
replaces the list (one URL = only that node). Exit code 0 = everything checkable matches (old state no node asked
still keeps is listed as OLD), 1 = a mismatch, 2 = something could not be checked, for example a transaction no node knows.

Last run 2026-12-23, right after the demo, with the default nodes: **137 checks OK, 0 mismatches, 0 OLD** — all 9
attack reasons STRICT, no eUSD left the vault during any attack (`deployments/bsc-testnet/verification/2026-12-23-demo-report.txt`
and the raw node answers `2026-12-23-demo-rpc-snapshot.json`). With `--build`: **141 checks OK** — the vault
implementation, its emergency module, the factory and the vault proxy equal this repository's build byte for byte
(`2026-12-23-demo-build-report.txt`).

The same checks run in any browser, with no installation: [`docs/proof/index.html`](proof/index.html) ("EPK
Proof of Security") loads the evidence file **from a fixed Git commit** (so the claims it checks cannot be
changed afterwards) and checks it live against the chain.

About the pause: lifting it is never automatic. Only the admin can schedule `unpause`, it waits out the
timelock (5 minutes here), the admin then executes it, and during the wait the guardians or the recovery key can
cancel it. Another `panic` invalidates it as well.

About the evacuation (design: [`EVACUATION_v2.md`](EVACUATION_v2.md)): the admin, the recovery key or an
optional evacuator (off by default, set through the timelock) can move every tracked asset at once — but only
to the cold wallet the owner registered in advance; nobody chooses the destination at the moment of the
emergency. Evacuating also pauses the vault and invalidates the same pending changes as `panic`: all but the removal or replacement of a
guardian and the recovery key's new admin. Guardians stop,
but never move funds. Changing the cold wallet is scheduled like any loosening change and waits three times the
vault's delay (on mainnet at least 2 days), so the guardians or the Watchtower can cancel it. Ordinary
payments never need an evacuation.
