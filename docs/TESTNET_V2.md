# EPK demo — BSC Testnet

Goal: prove on a real chain that the whole lifecycle of an EPK vault works: an AI agent pays on its own within
its limits, attacks are rejected, a guardian stops everything at once, the owner recovers through the timelock,
a stolen admin key is stopped by the Watchtower, and in an emergency the owner moves everything to the cold
wallet registered in advance — while an attempt to redirect that cold wallet with the stolen key is cancelled.
Network: BSC Testnet (chainId 97). Explorer: https://testnet.bscscan.com

Status: **done on 2026-12-10**, on an EPKVault **2.4.0** created through the **public 2.4.0 factory** (SDK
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
points the demo at the public 2.4.0 stack. On 2026-12-10 the BSC Testnet node refused transactions with a priority
fee below 0.1 gwei, and Foundry's own estimate was lower, so every `forge script` below also got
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
| EPKVault 2.4.0 implementation | [0xB391b1a92AEb6891DbC2f987eb5d117FC62FCc9E](https://testnet.bscscan.com/address/0xB391b1a92AEb6891DbC2f987eb5d117FC62FCc9E) |
| EPKVaultEmergency — the 2.4.0 release's emergency module, deployed by the implementation | [0xc6Eb413ddB07a19b0Bf69882074134873A2f4299](https://testnet.bscscan.com/address/0xc6Eb413ddB07a19b0Bf69882074134873A2f4299) |
| EPKRegistry with a security council (5-minute test-network release window) | [0x56B66a65300b2344c22191FD27a3C3Dccc958dfC](https://testnet.bscscan.com/address/0x56B66a65300b2344c22191FD27a3C3Dccc958dfC) |
| EPKVaultFactory for 2.4.0 — the SDK's public factory | [0x0d0D4F2590962816Fc9dA07CF55Fa9E645D4DD67](https://testnet.bscscan.com/address/0x0d0D4F2590962816Fc9dA07CF55Fa9E645D4DD67) |
| EPK Demo USD (eUSD) test token | [0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b](https://testnet.bscscan.com/address/0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b) |
| Demo vault (customer proxy) | [0x3554E5388D2C4E61830A40D83523cD3b2e5E2AB8](https://testnet.bscscan.com/address/0x3554E5388D2C4E61830A40D83523cD3b2e5E2AB8) |

Roles of the vault: admin/treasury `0xA2BD166173925E5b8E640f091b0f3bEcBbBE15f8`, guardians `0xcD3951cDfaB38c628a7396812c78C7F3d7C35f70` and `0xD1e73f683515D4A7a26D06AD6b0c64C62d4C7Fa0`,
recovery `0x858CD2931f1b4aFd83b4ef4f2b2cC6EA964AB41C`, session manager `0xbb99385fcf813F59d86d53F454755D48D019f862`, agent `0xcC3b10e3FcBFc15a0B7942B6f06A7c5efB3fde16`, the owner's cold
wallet `0x85d4f59F0466eD56D0E7567B3e4ed100e61b3289`.

## Transactions

| Step | What | Tx | Result |
|---|---|---|---|
| 1 | admin creates the demo vault through the public 2.4.0 factory (5-minute timelock, the owner's cold wallet registered) | [0x48700a9b…](https://testnet.bscscan.com/tx/0x48700a9b6ba7a09cb99eacf87401df832dcda9bb163972d03ede23d4625f7bf1) | success |
| 2 | setup finalized: 1,000 eUSD/day vault limit, 100 eUSD/day per agent session, only the treasury allowed | [0xeb93b998…](https://testnet.bscscan.com/tx/0xeb93b998b3d2014ad3d937d247d5a294c20e82cf954b682f7a1f56223fe726b7) | success |
| 3a | session manager opens an AI-agent session (3 days) | [0x5eadc8ba…](https://testnet.bscscan.com/tx/0x5eadc8ba5d0e80f9b3518cb9a855d2ce6f9bd277f729a23e67edd5bbe960c383) | success |
| 3b | the agent pays 50 eUSD to the treasury on its own | [0x4bdae3a1…](https://testnet.bscscan.com/tx/0x4bdae3a16f8717528049ae60060160c33874dd9a92dd6551851d724dfc62ec77) | success |
| 4a | agent pays 60 eUSD with 50 left in its budget | [0x255e9d65…](https://testnet.bscscan.com/tx/0x255e9d65b618b44b710d6ea162a9eb7b60910409541aa8b7b322aef6f6ab13a0) | **rejected**: `BudgetExceeded` |
| 4b | agent pays to a non-allowlisted address | [0x8ab696a3…](https://testnet.bscscan.com/tx/0x8ab696a3fcd05c9c542767f4b0b94bafa01ea7ef42d774c509642c15577f4796) | **rejected**: `DestinationNotAllowed` |
| 4c | agent calls approve (not in its envelope) | [0x6bd697d4…](https://testnet.bscscan.com/tx/0x6bd697d456d0d5afe6d90b66d89003b482e3b4285e8797118082bb3bc77dcb4c) | **rejected**: `CallNotAllowed` |
| 4d | batch signed by a key that is not the session key | [0xd8f5391f…](https://testnet.bscscan.com/tx/0xd8f5391f87e3841f12b48c07c1c5dda052ec0c9bfa0783412e17cfcd02bd3e05) | **rejected**: `BadSignature` |
| 4e | a stranger submits the agent's valid signature | [0xae981e54…](https://testnet.bscscan.com/tx/0xae981e547b551c3ce5e641971e93758fe0a4be39b68570d1c9c7043871d4b03d) | **rejected**: `AgentNotAllowed` |
| 5a | a guardian presses panic: everything stops at once | [0xc2ab54d6…](https://testnet.bscscan.com/tx/0xc2ab54d6383ac4f3465fdeeffe72b326aa7b5d5e9977e0faf8f2d0041be84460) | success |
| 5b | admin schedules unpause through the timelock (5 minutes on test networks) | [0xa508f587…](https://testnet.bscscan.com/tx/0xa508f587dc667b128f46b3ebb1aa686fe9ffbbc6c8ba03bb874d79e8952635ec) | success |
| 6a | admin executes the timelocked unpause (5 minutes after the panic) | [0x1d02c7dd…](https://testnet.bscscan.com/tx/0x1d02c7dd67f612818fe8f96d20dda84920bd69aa591f20bf65de6142b43d5439) | success |
| 6b | session manager opens a new agent session | [0x2b269963…](https://testnet.bscscan.com/tx/0x2b269963f6591aa2dabdebbd30050f47b3c2f7fb06ccda92b5a0080d84a9b01b) | success |
| 6c | the agent pays 10 eUSD through the new session | [0x61ee569f…](https://testnet.bscscan.com/tx/0x61ee569f9180d1bc9f0040a95c49d8408eece13ff4814a004c135a14f80fc292) | success |
| 6f | the agent tries to pay through the old (pre-panic) session | [0xe68f9e8c…](https://testnet.bscscan.com/tx/0xe68f9e8cc7c5e848cd0a9914f0e6ef26db7a7d49047481c1a243562dd2ee8aa8) | **rejected**: `PolicyInactive` |
| W1 | attacker with the stolen admin key schedules addDestination(0xBAD1) | [0xfbc80852…](https://testnet.bscscan.com/tx/0xfbc808526f7acba53c9e98d8172129e28268a2d9d5a152bc310e18ef1043d972) | success |
| W2 | the Watchtower (guardian2 key) cancels it, 6 blocks later | [0xcc9cdbf2…](https://testnet.bscscan.com/tx/0xcc9cdbf2484dd6cbbc1d4559ca36aaa22b9db80fcdb4f794fab6def50fcadd57) | success |
| W3 | attacker tries to execute the change anyway | [0xf7966da9…](https://testnet.bscscan.com/tx/0xf7966da91a95851886944db141671ee6ef8e0d17a47cf51dd510a697f4f66382) | **rejected**: `UnknownOperation` |
| E1 | attacker with the stolen admin key schedules setColdWallet(0xBAD2) — so that an evacuation would pay them | [0x901224e6…](https://testnet.bscscan.com/tx/0x901224e664e32dfda0ae36cd397ab94ce87fb392bd0ce419142b26580aa7b162) | success |
| E2 | the Watchtower (guardian2 key) cancels it, 4 blocks later | [0xc72b9dd1…](https://testnet.bscscan.com/tx/0xc72b9dd132322b49356525b6db7397063010c8fcdabe2ead1451eeab939ec809) | success |
| E3 | attacker tries to execute the cold-wallet change anyway | [0xdbbd2ee6…](https://testnet.bscscan.com/tx/0xdbbd2ee628d5e68c2ecf477e7539996725578c2be5f68f8108c94394adcc53d2) | **rejected**: `UnknownOperation` |
| E4 | a guardian tries to evacuate — guardians stop, they never move funds | [0x601a9c5f…](https://testnet.bscscan.com/tx/0x601a9c5f44c82c480c9e3a2d077aa54425c2af10e415d2971493660c0ba8aeb6) | **rejected**: `NotEvacuator` |
| E5 | the owner's recovery key evacuates everything to the cold wallet registered at setup (and pauses the vault) | [0x1efb3bd5…](https://testnet.bscscan.com/tx/0x1efb3bd53639b744d9f9fe1909b93307ed1a2623de5870b92519d52a3f28f905) | success |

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
| Code | every contract has code and its keccak256 hash equals the recorded one; the implementation must match the hash **pinned in the registry**; the vault's EIP-1967 slot must point to it; with `--build` the implementation, its emergency module, the factory and the vault proxy must equal this repository's compiled bytecode (immutables masked) |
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
replaces the list (one URL = only that node). Exit code 0 = everything checkable matches (details no node asked
still keeps are listed as OLD), 1 = a mismatch, 2 = something could not be checked.

Last run 2026-12-11, right after the demo, with the default nodes: **137 checks OK, 0 mismatches, 0 OLD** — all 9
attack reasons STRICT, no eUSD left the vault during any attack (`deployments/bsc-testnet/verification/2026-12-11T0012Z-demo-report.txt`
and the raw node answers `2026-12-11T0012Z-demo-rpc-snapshot.json`). With `--build`: **141 checks OK** — the vault
implementation, its emergency module, the factory and the vault proxy equal this repository's build byte for byte
(`2026-12-11T0012Z-demo-build-report.txt`).

The same checks run in any browser, with no installation: [`docs/proof/index.html`](proof/index.html) ("EPK
Proof of Security") loads the evidence file **from a fixed Git commit** (so the claims it checks cannot be
changed afterwards) and checks it live against the chain.

About the pause: lifting it is never automatic. Only the admin can schedule `unpause`, it waits out the
timelock (5 minutes here), the admin then executes it, and during the wait the guardians or the recovery key can
cancel it. Another `panic` invalidates it as well.

About the evacuation (design: [`EVACUATION_v2.md`](EVACUATION_v2.md)): the admin, the recovery key or an
optional evacuator (off by default, set through the timelock) can move every tracked asset at once — but only
to the cold wallet the owner registered in advance; nobody chooses the destination at the moment of the
emergency. Evacuating also pauses the vault and invalidates every pending change, like `panic`. Guardians stop,
but never move funds. Changing the cold wallet is scheduled like any loosening change and waits three times the
vault's delay (on mainnet at least 2 days), so the guardians or the Watchtower can cancel it. Ordinary
payments never need an evacuation.
