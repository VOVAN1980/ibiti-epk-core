# EPK demo — opBNB Testnet

Goal: show that EPK is not tied to one network. The same EPK code and the same demo as on BSC Testnet
([`TESTNET_V2.md`](TESTNET_V2.md)), run on **opBNB**, BNB Chain's fast layer 2. An AI agent pays on its own within its
limits; attacks are rejected; a guardian stops everything at once; the owner recovers through the timelock; a stolen
admin key is stopped by the Watchtower; and in an emergency the owner moves everything to the cold wallet registered
in advance, while an attempt to redirect that cold wallet with the stolen key is cancelled.
Network: opBNB Testnet (chainId 5611). Explorer: https://testnet.opbnbscan.com

Status: **done on 2026-12-24**, on an EPKVault **2.4.2** created through opBNB's **public 2.4.2 factory** (SDK
`networks.opbnbTestnet.epk.factory`; its registry has a security council — [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)).
The only code change for opBNB is one line: opBNB
Testnet joins the public test networks in [`contracts/v2/EPKChains.sol`](../contracts/v2/EPKChains.sol), so the
same minute-scale clocks apply as on BSC Testnet: 5-minute release window, 5-minute upgrade wait, timelock from
5 minutes (production: 7 days, at least 2 days and at least 1 hour). opBNB mainnet keeps the production rules,
like every mainnet (a unit test checks it). This vault's timelock is 5 minutes; a change of the cold wallet waits
three times as long. Testnet only, test token only, **not audited**.

## Roles (testnet keys in the local `.env`, never committed)

The same keys and limits as the BSC Testnet demo:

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

The stack of release 2.4.2 (implementation, emergency module, registry with a security council, public factory) was
deployed on the same day ([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)); `deployments/opbnb-testnet/epk-v2.json` points the
demo at it. From the repo root, with `$RPC` = `https://opbnb-testnet-rpc.bnbchain.org` (Foundry loads `.env`); the
scripts write to `deployments/opbnb-testnet/`:

| # | Command | What it proves |
|---|---|---|
| 1 | `V2_DELAY=300 forge script scripts/v2/SetupDemoVault.s.sol:SetupDemoVault --rpc-url $RPC --broadcast` | a vault created through the public factory and configured, the owner's cold wallet registered; 10,000 eUSD in it |
| 2 | `forge script scripts/v2/DemoSession.s.sol:DemoSession --rpc-url $RPC --broadcast` | an instant agent session; the agent pays 50 eUSD on its own |
| 3 | `python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-v2-attacks.json` | 5 attacks rejected on-chain |
| 4 | `forge script scripts/v2/DemoPanic.s.sol:DemoPanic --sig "panicAndScheduleUnpause()" --rpc-url $RPC --broadcast` | a guardian stops everything at once; unpausing goes through the timelock |
| 5 | five minutes later: `forge script scripts/v2/DemoPanic.s.sol:DemoPanic --sig "recover()" --rpc-url $RPC --broadcast`, then `python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-v2-after-panic.json` | service restored with a new session; the pre-panic session stays dead |
| 6 | `python watchtower/epk_watchtower.py --config watchtower/config.opbnb-testnet.json` running, then `forge script scripts/v2/DemoStolenKey.s.sol:DemoStolenKey --rpc-url $RPC --broadcast` and `python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-v2-stolen-key.json` | a change scheduled with the stolen admin key is cancelled by the Watchtower; executing it anyway is rejected |
| 7 | Watchtower still running: `forge script scripts/v2/DemoEvacuation.s.sol:DemoEvacuation --sig "redirect()" --rpc-url $RPC --broadcast`, then `python scripts/v2/demo_attacks.py deployments/opbnb-testnet/epk-v2-evacuation.json` | the stolen admin key tries to point the cold wallet at itself: the Watchtower cancels it, executing it anyway is rejected, and a guardian cannot evacuate |
| 8 | `forge script scripts/v2/DemoEvacuation.s.sol:DemoEvacuation --sig "evacuate()" --rpc-url $RPC --broadcast` | the recovery key moves everything to the cold wallet registered at setup, and the vault is paused |
| 9 | `python scripts/v2/build_demo_evidence.py --network opbnb-testnet` | writes `deployments/opbnb-testnet/epk-v2-evidence.json` from the receipts and the vault's state |

## Contracts

| Contract | Address |
|---|---|
| EPKVault 2.4.2 implementation | [0x76F4A114c50092e1022473eF6c6da15c8c6723B1](https://testnet.opbnbscan.com/address/0x76F4A114c50092e1022473eF6c6da15c8c6723B1) |
| EPKVaultEmergency — the 2.4.2 release's emergency module, deployed by the implementation | [0x592c4cD1AF935fcC8b06bF738de66322Bba1DA3f](https://testnet.opbnbscan.com/address/0x592c4cD1AF935fcC8b06bF738de66322Bba1DA3f) |
| EPKRegistry with a security council (5-minute test-network release window) | [0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd](https://testnet.opbnbscan.com/address/0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd) |
| EPKVaultFactory for 2.4.2 — the SDK's public factory | [0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF](https://testnet.opbnbscan.com/address/0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF) |
| EPK Demo USD (eUSD) test token | [0xD0F6C69aD004230b4383B72Dc848701e566BeA7C](https://testnet.opbnbscan.com/address/0xD0F6C69aD004230b4383B72Dc848701e566BeA7C) |
| Demo vault (customer proxy) | [0x12d1b094F99Aa3F9f8215FEAF1489D96FCaC640D](https://testnet.opbnbscan.com/address/0x12d1b094F99Aa3F9f8215FEAF1489D96FCaC640D) |

Roles of the vault: admin/treasury `0xA2BD166173925E5b8E640f091b0f3bEcBbBE15f8`, guardians `0xcD3951cDfaB38c628a7396812c78C7F3d7C35f70` and `0xD1e73f683515D4A7a26D06AD6b0c64C62d4C7Fa0`,
recovery `0x858CD2931f1b4aFd83b4ef4f2b2cC6EA964AB41C`, session manager `0xbb99385fcf813F59d86d53F454755D48D019f862`, agent `0xcC3b10e3FcBFc15a0B7942B6f06A7c5efB3fde16`, the owner's cold
wallet `0x85d4f59F0466eD56D0E7567B3e4ed100e61b3289`.

## Transactions

| Step | What | Tx | Result |
|---|---|---|---|
| 1 | admin creates the demo vault through the public 2.4.2 factory (5-minute timelock, the owner's cold wallet registered) | [0x05092e30…](https://testnet.opbnbscan.com/tx/0x05092e3011d1b1040828a737479d8d157766847b11f7227bf563f396bb35a9d0) | success |
| 2 | setup finalized: 1,000 eUSD/day vault limit, 100 eUSD/day per agent session, only the treasury allowed | [0x0e58ae55…](https://testnet.opbnbscan.com/tx/0x0e58ae555da74a26cec89156cb488111a570a45768e49c8eb24ea1c83d3433b9) | success |
| 3a | session manager opens an AI-agent session (3 days) | [0x394e115a…](https://testnet.opbnbscan.com/tx/0x394e115a89e23e31717e60b9167d877f1aed2adb61d7d6f8c4d86fc1ef7f731b) | success |
| 3b | the agent pays 50 eUSD to the treasury on its own | [0x712e3f92…](https://testnet.opbnbscan.com/tx/0x712e3f92718b55d40b516e1a895ac77ac127081861c7da0da7f03cb6eed371ea) | success |
| 4a | agent pays 60 eUSD with 50 left in its budget | [0x49ad9d21…](https://testnet.opbnbscan.com/tx/0x49ad9d21784ce4d4c02225b2ec6af60aec4132f1f1230a283d7a5511510689fe) | **rejected**: `BudgetExceeded` |
| 4b | agent pays to a non-allowlisted address | [0x78b134fc…](https://testnet.opbnbscan.com/tx/0x78b134fcb37d60fcb9dea4ef4d564fce99cdac874a735a644f968a0113dc4439) | **rejected**: `DestinationNotAllowed` |
| 4c | agent calls approve (not in its envelope) | [0x61481c9b…](https://testnet.opbnbscan.com/tx/0x61481c9b4fc937f8885e31ecf22e64e2fd926fc7aa9769f21d9d3a0d4873b9a8) | **rejected**: `CallNotAllowed` |
| 4d | batch signed by a key that is not the session key | [0x97981441…](https://testnet.opbnbscan.com/tx/0x97981441b4ef3728c8005c5c5bb3ac2ec41f64a8fb353c3e09e65288f8a0e3a8) | **rejected**: `BadSignature` |
| 4e | a stranger submits the agent's valid signature | [0xda171c6d…](https://testnet.opbnbscan.com/tx/0xda171c6d7ea88c7d1454cc2e916824467cd7e35040dfacfb1e33399d10162b17) | **rejected**: `AgentNotAllowed` |
| 5a | a guardian presses panic: everything stops at once | [0x3a7d2713…](https://testnet.opbnbscan.com/tx/0x3a7d27131ded7d9eeb4089d673308ec7c1e6b27336cecc8221cda2d1cce9e7bc) | success |
| 5b | admin schedules unpause through the timelock (5 minutes on test networks) | [0x2514c1bd…](https://testnet.opbnbscan.com/tx/0x2514c1bdd1b771073e6c3c048bf04251d64a6a8f1e874aff4df6ddc1841f4f15) | success |
| 6a | admin executes the timelocked unpause (5 minutes after the panic) | [0x29597bdf…](https://testnet.opbnbscan.com/tx/0x29597bdf0568cba5111b1c36ee1c425407e545e41723b1007ab1bfd29b233bb4) | success |
| 6b | session manager opens a new agent session | [0x5fbbf7fb…](https://testnet.opbnbscan.com/tx/0x5fbbf7fbf5e6fcd567092c917309348623df9156dd64af6c6d617971bdd7a8c5) | success |
| 6c | the agent pays 10 eUSD through the new session | [0x9b4790f0…](https://testnet.opbnbscan.com/tx/0x9b4790f0de70867b6a22ccd3a2de0faae10963ebfe648cd83618d123d1fbd612) | success |
| 6f | the agent tries to pay through the old (pre-panic) session | [0x4289d8fd…](https://testnet.opbnbscan.com/tx/0x4289d8fdf631dd18d605606ecc22f2b018115b5bc3973dcbc18ca57a761488e0) | **rejected**: `PolicyInactive` |
| W1 | attacker with the stolen admin key schedules addDestination(0xBAD1) | [0x24910449…](https://testnet.opbnbscan.com/tx/0x24910449459fea691daec7ab7ecc495406dbb2393c23f5fbd9941bdefa694568) | success |
| W2 | the Watchtower (guardian2 key) cancels it, 34 blocks later | [0xde1de53e…](https://testnet.opbnbscan.com/tx/0xde1de53ea4ab27b309add6de86aff2274a36aea99080cf9c9570ed1b1759c08a) | success |
| W3 | attacker tries to execute the change anyway | [0xef7ae813…](https://testnet.opbnbscan.com/tx/0xef7ae813a8ee3e646e4dba88af1216b28c66c6cc4c8b20e5be20f95da67212e5) | **rejected**: `UnknownOperation` |
| E1 | attacker with the stolen admin key schedules setColdWallet(0xBAD2) — so that an evacuation would pay them | [0xbae5c993…](https://testnet.opbnbscan.com/tx/0xbae5c99352f495872fa642c0367d3425fff229610bb61f2c4d4b6f8ef2b7d10f) | success |
| E2 | the Watchtower (guardian2 key) cancels it, 33 blocks later | [0x027d77a1…](https://testnet.opbnbscan.com/tx/0x027d77a1f1f879595378fa47296a64748ec67a8e3633952dafe23fc0ffdb1513) | success |
| E3 | attacker tries to execute the cold-wallet change anyway | [0xf7f713df…](https://testnet.opbnbscan.com/tx/0xf7f713df85f5eb9eef1f4faeea7b9f1c5b06783153c34c8fb54a0992d9e99be8) | **rejected**: `UnknownOperation` |
| E4 | a guardian tries to evacuate — guardians stop, they never move funds | [0x25b7a262…](https://testnet.opbnbscan.com/tx/0x25b7a262b4f74e6c2aaa727c6a3c3e2b66a2a752f847b88815b91b82fb61b5c7) | **rejected**: `NotEvacuator` |
| E5 | the owner's recovery key evacuates everything to the cold wallet registered at setup (and pauses the vault) | [0xab7c5085…](https://testnet.opbnbscan.com/tx/0xab7c508524f1736f23aac20ae2be243d4b7b3d163d8ca2aa092e7e723edd4f7b) | success |

Not a single eUSD left the vault during any attack: 10,000 eUSD funded, minus the agent's own 50 and
10 eUSD payments to the treasury = 9,940 eUSD. `0xBAD1` never became an allowed destination. Then the
evacuation moved all 9,940 eUSD to the owner's cold wallet — the one registered at setup; `0xBAD2`
never became the cold wallet — and paused the vault (0 eUSD left in it).

**The Watchtower on opBNB.** opBNB makes a block every 0.25 seconds (BSC Testnet: about 0.45 s), so the same
reaction spans more blocks: the stolen key's change was cancelled 34 blocks, **8.5 seconds**, after it was
mined (W1 → W2), and the cold-wallet redirect 33 blocks, **8.3 seconds**, later (E1 → E2), by the blocks'
own millisecond timestamps. The Watchtower asked the nodes every 2 seconds and saw each cancel confirmed about 7 seconds
after it saw the change; its log of the run: [`deployments/opbnb-testnet/watchtower/2026-12-24-alerts.log`](../deployments/opbnb-testnet/watchtower/2026-12-24-alerts.log).
Each change would only have taken effect 5 minutes (the cold wallet: 15 minutes) after it was scheduled.

## Check it yourself

The same claims are written in machine-readable form in `deployments/opbnb-testnet/epk-v2-evidence.json`, and one
command (Python 3 only — no Foundry, no keys, no packages) checks every one of them against free public opBNB
Testnet nodes:

```bash
python scripts/v2/verify_evidence.py --network opbnb-testnet      # add --build after `forge build` to compare bytecode with this repository's source
```

The checks are the same as for BSC Testnet ([`TESTNET_V2.md`](TESTNET_V2.md#check-it-yourself)) with one
difference: **no free opBNB node offers execution traces** (`debug_traceTransaction`), so the reason of every
rejected attack is proven by **REPLAY** — the same transaction replayed against the state right before its block,
plus a check that no earlier transaction in that block touched the vault or the token.

**How long history lasts** (old state tested again on 2026-12-24, the rest on 2026-11-14):

| Node | Old transactions and receipts | Old state (checkpoints, replays) | Old event logs |
|---|---|---|---|
| `opbnb-testnet-rpc.bnbchain.org` (BNB Chain's own) | yes (receipts 8 days old still returned) | about 30 seconds | yes, 5,000 blocks per request (tested on recent blocks) |
| `5611.rpc.thirdweb.com` | yes | about 30 seconds (an archive until December 2026) | yes, 1,000 blocks per request |
| `opbnb-testnet.publicnode.com` | yes (receipts 8 days old still returned) | about 30 seconds | yes, 5,000 blocks per request (tested on recent blocks) |

**What that means here.** Since December 2026 no free node keeps the old state a replay needs. So what the checks ask was
read from these public nodes within seconds of every transaction of the run and stored, each answer with its node and time
(`deployments/opbnb-testnet/verification/2026-12-24-recorded-state.json`). Against that record, with `--build`:
**153 checks OK, 0 mismatches, 0 OLD** — all 9 attack reasons proven by REPLAY, no eUSD left the vault during any attack, and the
vault implementation, its emergency module, the factory and the vault proxy equal this repository's build byte for byte
(`2026-12-24-demo-build-report.txt` next to it).

Anyone who runs the command today, with the default nodes, gets **125 checks OK, 0 mismatches, 12 OLD**
(`2026-12-24-demo-report.txt`): every transaction, its sender, its events, the amounts, that each attack was rejected and that
nothing left the vault are still checked live. Only the *reason* of the 9 rejections and 3 limit and budget values need an archive
node. For reasons anyone can still check, see BSC Testnet, where they are read from execution traces.

The same checks run in any browser, with no installation: [`docs/proof/index.html?net=opbnb`](proof/index.html)
("EPK Proof of Security", switch to opBNB Testnet) loads the evidence file **from a fixed Git commit** and checks it
live against the chain.

The guard demo (protected swaps on the real PancakeSwap V2 router, ThreatFeed V2, agent sessions with and
without a guard) also ran on opBNB Testnet, on its own vault: [`TESTNET_OPBNB_GUARDS.md`](TESTNET_OPBNB_GUARDS.md).
The opt-in upgrade of an existing vault ran on opBNB Testnet too: on 2026-12-24 a vault moved to 2.4.2 at the same
address with the same funds, through the SDK, after its own 5-minute timelock
([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)). The code is the same on both networks.
