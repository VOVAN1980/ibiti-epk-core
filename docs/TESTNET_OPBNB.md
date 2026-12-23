# EPK demo — opBNB Testnet

Goal: show that EPK is not tied to one network. The same EPK code and the same demo as on BSC Testnet
([`TESTNET_V2.md`](TESTNET_V2.md)), run on **opBNB**, BNB Chain's fast layer 2. An AI agent pays on its own within its
limits; attacks are rejected; a guardian stops everything at once; the owner recovers through the timelock; a stolen
admin key is stopped by the Watchtower; and in an emergency the owner moves everything to the cold wallet registered
in advance, while an attempt to redirect that cold wallet with the stolen key is cancelled.
Network: opBNB Testnet (chainId 5611). Explorer: https://testnet.opbnbscan.com

Status: **done on 2026-12-23**, on an EPKVault **2.4.1** created through opBNB's **public 2.4.1 factory** (SDK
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

The stack of release 2.4.1 (implementation, emergency module, registry with a security council, public factory) was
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
| EPKVault 2.4.1 implementation | [0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566](https://testnet.opbnbscan.com/address/0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566) |
| EPKVaultEmergency — the 2.4.1 release's emergency module, deployed by the implementation | [0xeD3e6286eD0cCc0d9852f91fFDffB506b5F40B0e](https://testnet.opbnbscan.com/address/0xeD3e6286eD0cCc0d9852f91fFDffB506b5F40B0e) |
| EPKRegistry with a security council (5-minute test-network release window) | [0x3Bb2d763d6171b355F8110b7ad695773d9d1de92](https://testnet.opbnbscan.com/address/0x3Bb2d763d6171b355F8110b7ad695773d9d1de92) |
| EPKVaultFactory for 2.4.1 — the SDK's public factory | [0x54F86671760437E672CA555c6F429D75aBba5611](https://testnet.opbnbscan.com/address/0x54F86671760437E672CA555c6F429D75aBba5611) |
| EPK Demo USD (eUSD) test token | [0xD0F6C69aD004230b4383B72Dc848701e566BeA7C](https://testnet.opbnbscan.com/address/0xD0F6C69aD004230b4383B72Dc848701e566BeA7C) |
| Demo vault (customer proxy) | [0x8E75C650DD793567F5B6d02332c207216107867C](https://testnet.opbnbscan.com/address/0x8E75C650DD793567F5B6d02332c207216107867C) |

Roles of the vault: admin/treasury `0xA2BD166173925E5b8E640f091b0f3bEcBbBE15f8`, guardians `0xcD3951cDfaB38c628a7396812c78C7F3d7C35f70` and `0xD1e73f683515D4A7a26D06AD6b0c64C62d4C7Fa0`,
recovery `0x858CD2931f1b4aFd83b4ef4f2b2cC6EA964AB41C`, session manager `0xbb99385fcf813F59d86d53F454755D48D019f862`, agent `0xcC3b10e3FcBFc15a0B7942B6f06A7c5efB3fde16`, the owner's cold
wallet `0x85d4f59F0466eD56D0E7567B3e4ed100e61b3289`.

## Transactions

| Step | What | Tx | Result |
|---|---|---|---|
| 1 | admin creates the demo vault through the public 2.4.1 factory (5-minute timelock, the owner's cold wallet registered) | [0x64ebe8ea…](https://testnet.opbnbscan.com/tx/0x64ebe8ea40cb0a70a8bc5f0ff430b33dd96317bbaab74084e0e4870a6aca7aec) | success |
| 2 | setup finalized: 1,000 eUSD/day vault limit, 100 eUSD/day per agent session, only the treasury allowed | [0x1c208585…](https://testnet.opbnbscan.com/tx/0x1c208585a69e8a45fb26137933340118e11875d99a08c0a07c3d9c1a615df792) | success |
| 3a | session manager opens an AI-agent session (3 days) | [0x943f426a…](https://testnet.opbnbscan.com/tx/0x943f426a569bd0b2fa00e436c13a4a850be20a518fa4b3414220362b74563e9b) | success |
| 3b | the agent pays 50 eUSD to the treasury on its own | [0x0e9db0fd…](https://testnet.opbnbscan.com/tx/0x0e9db0fd1fad6cfa1288fec6ca02c940db71c2d20c218ac3f18e46db6f0c8341) | success |
| 4a | agent pays 60 eUSD with 50 left in its budget | [0x277aa53d…](https://testnet.opbnbscan.com/tx/0x277aa53da791c949a64af90ad50907a5c20938122ac7b7a29453ecb6f793ae83) | **rejected**: `BudgetExceeded` |
| 4b | agent pays to a non-allowlisted address | [0xcac6566d…](https://testnet.opbnbscan.com/tx/0xcac6566d9c9edf5744777eed8cc790b733bdf7f305a0870d0aa1928b8938100d) | **rejected**: `DestinationNotAllowed` |
| 4c | agent calls approve (not in its envelope) | [0xffc7d24b…](https://testnet.opbnbscan.com/tx/0xffc7d24b569e219f57fafd6ca4f9655a75d3da3968ac3f46ddc455eb6e485a3a) | **rejected**: `CallNotAllowed` |
| 4d | batch signed by a key that is not the session key | [0x30a99555…](https://testnet.opbnbscan.com/tx/0x30a995556e1eb66b7d93f61951f9f2e72685f9f15a2c088d532b6893960dc06e) | **rejected**: `BadSignature` |
| 4e | a stranger submits the agent's valid signature | [0x4d66dba2…](https://testnet.opbnbscan.com/tx/0x4d66dba22105eabbb1b55cc71c2f852849c0d833fa2ac0c37bed799abf67cddb) | **rejected**: `AgentNotAllowed` |
| 5a | a guardian presses panic: everything stops at once | [0x2ec2a5cb…](https://testnet.opbnbscan.com/tx/0x2ec2a5cb7523dda34d73ed17da5e0dac922466a8d9b7e3aa5c18a9177e4aff92) | success |
| 5b | admin schedules unpause through the timelock (5 minutes on test networks) | [0x0782d404…](https://testnet.opbnbscan.com/tx/0x0782d4040a36117e8493737bf36670e8cd901253467e7e10cf675565370b1cc9) | success |
| 6a | admin executes the timelocked unpause (5 minutes after the panic) | [0x6a588960…](https://testnet.opbnbscan.com/tx/0x6a5889606f61340dd05b540cf8979ffdc58f352f90078f945fcf041dd8767994) | success |
| 6b | session manager opens a new agent session | [0x1fec203b…](https://testnet.opbnbscan.com/tx/0x1fec203b54af1ca019efa692ac84a9b7814ea9272fc95b4ac3f66e2c2b07dedb) | success |
| 6c | the agent pays 10 eUSD through the new session | [0x93c3aa6a…](https://testnet.opbnbscan.com/tx/0x93c3aa6ad75e1ef5f8a65ef9e81aa75f12deadae43b76889a8744af326f96d8a) | success |
| 6f | the agent tries to pay through the old (pre-panic) session | [0x75051f29…](https://testnet.opbnbscan.com/tx/0x75051f290f42ca9b8e56959e806116e6ae55b4d491a5292f5d892634492571c0) | **rejected**: `PolicyInactive` |
| W1 | attacker with the stolen admin key schedules addDestination(0xBAD1) | [0x349bf05a…](https://testnet.opbnbscan.com/tx/0x349bf05acd96500a8ed7dc04be2b7c33c34d723dcd77b8ca4daff93c705e17a0) | success |
| W2 | the Watchtower (guardian2 key) cancels it, 24 blocks later | [0x21353c35…](https://testnet.opbnbscan.com/tx/0x21353c3579c86a21392600ef2bd045256131f611758a2cf82e1cac0ac42e4804) | success |
| W3 | attacker tries to execute the change anyway | [0x8c7ca8da…](https://testnet.opbnbscan.com/tx/0x8c7ca8da1e3328d52501155ae76558139f2b5d3fb8f352bc3645742a730a6148) | **rejected**: `UnknownOperation` |
| E1 | attacker with the stolen admin key schedules setColdWallet(0xBAD2) — so that an evacuation would pay them | [0xd1f71fd6…](https://testnet.opbnbscan.com/tx/0xd1f71fd6e03c4a156d5ec9d966546e7639c95c2bfb20d9b97c0cdab3f6c305ff) | success |
| E2 | the Watchtower (guardian2 key) cancels it, 23 blocks later | [0xff23ff0b…](https://testnet.opbnbscan.com/tx/0xff23ff0b2f38848231e4e86a408d87b6b0f54290c05490dfdf766ff176e8633c) | success |
| E3 | attacker tries to execute the cold-wallet change anyway | [0xa599ef5b…](https://testnet.opbnbscan.com/tx/0xa599ef5ba5a19df7ba0ec8054ebf9a59f9e9946c0b5f304ce07bb59118db054e) | **rejected**: `UnknownOperation` |
| E4 | a guardian tries to evacuate — guardians stop, they never move funds | [0xcef3b0f2…](https://testnet.opbnbscan.com/tx/0xcef3b0f2e9b6fa9c45168647f7d8296649fbab57b72b43998d23d8f9e5ccbac4) | **rejected**: `NotEvacuator` |
| E5 | the owner's recovery key evacuates everything to the cold wallet registered at setup (and pauses the vault) | [0x6f8e76eb…](https://testnet.opbnbscan.com/tx/0x6f8e76eb2ec3457540ec8477773f3c84e29e9d089f595ecad34814c80ec1cc68) | success |

Not a single eUSD left the vault during any attack: 10,000 eUSD funded, minus the agent's own 50 and
10 eUSD payments to the treasury = 9,940 eUSD. `0xBAD1` never became an allowed destination. Then the
evacuation moved all 9,940 eUSD to the owner's cold wallet — the one registered at setup; `0xBAD2`
never became the cold wallet — and paused the vault (0 eUSD left in it).

**The Watchtower on opBNB.** opBNB makes a block every 0.25 seconds (BSC Testnet: about 0.45 s), so the same
reaction spans more blocks: the stolen key's change was cancelled 24 blocks, **6 seconds**, after it was
mined (W1 → W2), and the cold-wallet redirect 23 blocks, **5.8 seconds**, later (E1 → E2), by the blocks'
own millisecond timestamps. The Watchtower asked the nodes every 2 seconds and saw each cancel confirmed about 5 seconds
after it saw the change; its log of the run: [`deployments/opbnb-testnet/watchtower/2026-12-23-alerts.log`](../deployments/opbnb-testnet/watchtower/2026-12-23-alerts.log).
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

**How long history lasts** (tested 2026-11-14):

| Node | Old transactions and receipts | Old state (checkpoints, replays) | Old event logs |
|---|---|---|---|
| `opbnb-testnet-rpc.bnbchain.org` (BNB Chain's own) | yes (receipts 8 days old still returned) | no (recent blocks only) | yes, 5,000 blocks per request (tested on recent blocks) |
| `5611.rpc.thirdweb.com` | yes | yes (archive) | yes, 1,000 blocks per request |
| `opbnb-testnet.publicnode.com` | yes (receipts 8 days old still returned) | no (recent blocks only) | yes, 5,000 blocks per request (tested on recent blocks) |

Last run 2026-12-23, right after the demo, with the default nodes: **146 checks OK, 0 mismatches, 0 OLD** — all 9
attack reasons proven by REPLAY, no eUSD left the vault during any attack
(`deployments/opbnb-testnet/verification/2026-12-23-demo-report.txt` and the raw node answers
`2026-12-23-demo-rpc-snapshot.json`). With `--build`: **150 checks OK** — the vault implementation, its emergency
module, the factory and the vault proxy equal this repository's build byte for byte (`2026-12-23-demo-build-report.txt`).

The same checks run in any browser, with no installation: [`docs/proof/index.html?net=opbnb`](proof/index.html)
("EPK Proof of Security", switch to opBNB Testnet) loads the evidence file **from a fixed Git commit** and checks it
live against the chain.

The guard demo (protected swaps on the real PancakeSwap V2 router, ThreatFeed V2, agent sessions with and
without a guard) also ran on opBNB Testnet, on its own vault: [`TESTNET_OPBNB_GUARDS.md`](TESTNET_OPBNB_GUARDS.md).
The opt-in upgrade of an existing vault ran on opBNB Testnet too: on 2026-12-23 a vault moved to 2.4.1 at the same
address with the same funds, through the SDK, after its own 5-minute timelock
([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)). The code is the same on both networks.
