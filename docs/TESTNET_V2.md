# EPK demo — BSC Testnet

Goal: prove on a real chain that the whole lifecycle of an EPK vault works: an AI agent pays on its own within
its limits, attacks are rejected, a guardian stops everything at once, the owner recovers through the timelock,
a stolen admin key is stopped by the Watchtower, and in an emergency the owner moves everything to the cold
wallet registered in advance — while an attempt to redirect that cold wallet with the stolen key is cancelled.
Network: BSC Testnet (chainId 97). Explorer: https://testnet.bscscan.com

Status: **done on 2026-12-24**, on an EPKVault **2.4.2** created through the **public 2.4.2 factory** (SDK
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
points the demo at the public 2.4.2 stack. The BSC Testnet nodes refuse transactions with a priority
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
| EPKVault 2.4.2 implementation | [0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a](https://testnet.bscscan.com/address/0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a) |
| EPKVaultEmergency — the 2.4.2 release's emergency module, deployed by the implementation | [0x55E5A81ad38C0681B16DF2eF97aD4091b803185C](https://testnet.bscscan.com/address/0x55E5A81ad38C0681B16DF2eF97aD4091b803185C) |
| EPKRegistry with a security council (5-minute test-network release window) | [0x8983E0644f95364b133AD56ba45e006BE54041BD](https://testnet.bscscan.com/address/0x8983E0644f95364b133AD56ba45e006BE54041BD) |
| EPKVaultFactory for 2.4.2 — the SDK's public factory | [0x6058f288453136946f6e5E5071dB975804e69B1a](https://testnet.bscscan.com/address/0x6058f288453136946f6e5E5071dB975804e69B1a) |
| EPK Demo USD (eUSD) test token | [0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b](https://testnet.bscscan.com/address/0x84649B8cb58A572a9DA6F00b24D1Dc6412443d8b) |
| Demo vault (customer proxy) | [0xDfa35ce3B2d5C86cFD793Eb4Fd811ecaAD4D711e](https://testnet.bscscan.com/address/0xDfa35ce3B2d5C86cFD793Eb4Fd811ecaAD4D711e) |

Roles of the vault: admin/treasury `0xA2BD166173925E5b8E640f091b0f3bEcBbBE15f8`, guardians `0xcD3951cDfaB38c628a7396812c78C7F3d7C35f70` and `0xD1e73f683515D4A7a26D06AD6b0c64C62d4C7Fa0`,
recovery `0x858CD2931f1b4aFd83b4ef4f2b2cC6EA964AB41C`, session manager `0xbb99385fcf813F59d86d53F454755D48D019f862`, agent `0xcC3b10e3FcBFc15a0B7942B6f06A7c5efB3fde16`, the owner's cold
wallet `0x85d4f59F0466eD56D0E7567B3e4ed100e61b3289`.

## Transactions

| Step | What | Tx | Result |
|---|---|---|---|
| 1 | admin creates the demo vault through the public 2.4.2 factory (5-minute timelock, the owner's cold wallet registered) | [0x1d879752…](https://testnet.bscscan.com/tx/0x1d879752611426ccd1b5dabf50d2180dbb777de867d99f6e5ff19a3f72c05fd7) | success |
| 2 | setup finalized: 1,000 eUSD/day vault limit, 100 eUSD/day per agent session, only the treasury allowed | [0xefa3cb43…](https://testnet.bscscan.com/tx/0xefa3cb43fbb8655d525eaeeb3153377e2d93862d6c47957b83f1e94762f150f3) | success |
| 3a | session manager opens an AI-agent session (3 days) | [0xe3f3a9eb…](https://testnet.bscscan.com/tx/0xe3f3a9eb24dbdd8219372a31d732f791d94aefc17440e57c62b067f280607c3d) | success |
| 3b | the agent pays 50 eUSD to the treasury on its own | [0x21f3e36e…](https://testnet.bscscan.com/tx/0x21f3e36e25ff8d59e76817a393c9eb449bd89c212968a777d3e393d92be6331a) | success |
| 4a | agent pays 60 eUSD with 50 left in its budget | [0xef05668c…](https://testnet.bscscan.com/tx/0xef05668c1d9362e0f7465875b3618695210999e7565640d80d6c46485c91bc2d) | **rejected**: `BudgetExceeded` |
| 4b | agent pays to a non-allowlisted address | [0x4401a36c…](https://testnet.bscscan.com/tx/0x4401a36c95b10047b8d38a46b389f9f7392d751ac16f8cae738bfd4da7847cd3) | **rejected**: `DestinationNotAllowed` |
| 4c | agent calls approve (not in its envelope) | [0x25620c51…](https://testnet.bscscan.com/tx/0x25620c51f0e973c51749d439f6177f593873f25b85b640ea106a2d2d2c47e060) | **rejected**: `CallNotAllowed` |
| 4d | batch signed by a key that is not the session key | [0x32ac574c…](https://testnet.bscscan.com/tx/0x32ac574cc3fb8da4f253008a91f5fe042db2a3abcb95b868dbfdb67e1a9f56b4) | **rejected**: `BadSignature` |
| 4e | a stranger submits the agent's valid signature | [0xe674d508…](https://testnet.bscscan.com/tx/0xe674d50889ec05e5e15a519f179b3a78922106707a461271942758e0023a09d4) | **rejected**: `AgentNotAllowed` |
| 5a | a guardian presses panic: everything stops at once | [0xa2f026e3…](https://testnet.bscscan.com/tx/0xa2f026e3209b801612dc9030afc9b93d3d5ad086086fcdfd7bdc006118a03195) | success |
| 5b | admin schedules unpause through the timelock (5 minutes on test networks) | [0x2af56d5d…](https://testnet.bscscan.com/tx/0x2af56d5dbbf95933a854cd39a7827dd2e1c2db18cd696484f5ca231f2412c2bf) | success |
| 6a | admin executes the timelocked unpause (5 minutes after the panic) | [0xeca57efa…](https://testnet.bscscan.com/tx/0xeca57efa630d2a0864fad7d3b793f89584c25b823a5ade079b1d382c1a333321) | success |
| 6b | session manager opens a new agent session | [0x1d46dac6…](https://testnet.bscscan.com/tx/0x1d46dac670339ea6b1016821d120a3cdc76d6d06f68bc27c7496659b965187db) | success |
| 6c | the agent pays 10 eUSD through the new session | [0xed819428…](https://testnet.bscscan.com/tx/0xed81942897d7a47049f1509d677532c542936ca28a8baf9d23cebfd794c3d2bf) | success |
| 6f | the agent tries to pay through the old (pre-panic) session | [0xa0fafaf9…](https://testnet.bscscan.com/tx/0xa0fafaf94f991fec9a99051152a23e3fe50d4e888374179331f03e725370ed74) | **rejected**: `PolicyInactive` |
| W1 | attacker with the stolen admin key schedules addDestination(0xBAD1) | [0xba87a851…](https://testnet.bscscan.com/tx/0xba87a85178be1b17f8c0b0c3a9dd6c3d998a2a3c2b61fdab6342f07301a9e6eb) | success |
| W2 | the Watchtower (guardian2 key) cancels it, 15 blocks later | [0xc4a41536…](https://testnet.bscscan.com/tx/0xc4a41536fef4534f769061efedd591cce8464b2a009ed81194b99acd3d318529) | success |
| W3 | attacker tries to execute the change anyway | [0x0c18caba…](https://testnet.bscscan.com/tx/0x0c18cabaee3147b639d35110ba341e69062d3527545f71e4c4c3aa08031e3c7d) | **rejected**: `UnknownOperation` |
| E1 | attacker with the stolen admin key schedules setColdWallet(0xBAD2) — so that an evacuation would pay them | [0xd89c1045…](https://testnet.bscscan.com/tx/0xd89c10452877c5b95c323e7d85d0920dbd8f774f80fbf7907b156a6b40cc1933) | success |
| E2 | the Watchtower (guardian2 key) cancels it, 10 blocks later | [0x7220e49d…](https://testnet.bscscan.com/tx/0x7220e49df9b9df1e0001c746fbe28bbcb6ab4eb42ef3f46609b0255fc47b4fb6) | success |
| E3 | attacker tries to execute the cold-wallet change anyway | [0x0d2734ba…](https://testnet.bscscan.com/tx/0x0d2734ba4c6232b69f94ceff4a575cf7c1d96e5d010c5024f8bca2213a9cfea0) | **rejected**: `UnknownOperation` |
| E4 | a guardian tries to evacuate — guardians stop, they never move funds | [0xd4cb68bf…](https://testnet.bscscan.com/tx/0xd4cb68bf8fb6ff35294ec516bdab2a340da1231b46006970605fc95027a4f417) | **rejected**: `NotEvacuator` |
| E5 | the owner's recovery key evacuates everything to the cold wallet registered at setup (and pauses the vault) | [0xf3ef850c…](https://testnet.bscscan.com/tx/0xf3ef850c343d672ba6bba9e553c71be43e479e8f59391218b427518bd1e67850) | success |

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

Last run 2026-12-24, right after the demo, with the default nodes: **137 checks OK, 0 mismatches, 0 OLD** — all 9
attack reasons STRICT, no eUSD left the vault during any attack (`deployments/bsc-testnet/verification/2026-12-24-demo-report.txt`
and the raw node answers `2026-12-24-demo-rpc-snapshot.json`). With `--build`: **144 checks OK** — the vault
implementation, its emergency module, the factory and the vault proxy equal this repository's build byte for byte
(`2026-12-24-demo-build-report.txt`).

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
