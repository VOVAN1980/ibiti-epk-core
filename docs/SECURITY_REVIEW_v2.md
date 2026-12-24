# EPK v2 (EPKVault) — Internal Security Review

| | |
|---|---|
| Scope | `contracts/v2/EPKVault.sol`, `contracts/v2/EPKVaultFactory.sol`, `contracts/v2/EPKRegistry.sol` (upgrade mechanism: second and third rounds, §1b–§1c); fifth round (§1e): also the guards, Watchtower, SDK, website and operations |
| Date | 2026-11-06 (§1e: 2026-11-08) |
| Method | Internal review by a separate AI agent (code reading + Foundry proof-of-concept tests), fixes by the developer, regression tests for every finding |
| Status | All high / medium findings fixed. **Not an independent audit.** |

> ⚠️ This document records an internal review. It is **not** a substitute for an independent audit by a
> professional security firm. EPK v2 must not hold significant real funds before such an audit,
> a public testnet period and a bug bounty.

## 1. Findings

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| H-1 | High | `approve` cost nothing against the limit, had no upper bound and survived `panic`; the spender could pull everything later, outside `execute` | **Fixed** — batches (`Call[]`); every allowance created in a batch must be **zero when the batch ends** (approve → use → approve 0); `increaseAllowance` treated like `approve`; `setApprovalForAll(…, true)` forbidden | `test_allowanceCannotOutliveTheBatch`, `test_batchApproveUseResetWorksAndIsCounted`, `test_setApprovalForAllForbidden`, `invariant_noAllowanceSurvives` |
| M-1 | Medium | A single guardian could freeze the vault forever (panic + cancel every unpause and its own removal) | **Fixed** — at least 2 guardians required to go live, admin can never be a guardian; removing/replacing a guardian is *shielded*: that guardian cannot cancel it and a panic does not invalidate it | `test_rogueGuardianCannotFreezeForever`, `test_guardianCountCannotDropBelowMinimum`, `test_finalizeNeedsTwoGuardians_adminIsNeverGuardian` |
| M-2 | Medium | No recovery from a lost or compromised admin key | **Fixed** — optional `recovery` key: `recoverAdmin` schedules an admin change with 2× delay that survives panic and that the admin cannot cancel; any guardian can veto it (stolen recovery key) | `test_recoveryReplacesLostOrStolenAdmin`, `test_guardianCanVetoStolenRecoveryKey` |
| L-1 | Low | ERC-1271 check compared only the first 4 bytes of the answer (an echoing contract accepted any signature) | **Fixed** — answer must be exactly the 32-byte ABI-encoded magic value | `test_echoContractIsNotAValidSigner` |
| L-2 | Low | The plain-native-transfer permission (selector `0x00000000`) also allowed calldata starting with four zero bytes | **Fixed** — non-empty calldata may never use the zero selector | `test_zeroSelectorWithDataRejected` |
| L-3 | Low | A tracked token whose `balanceOf` reverts blocks every `execute` | **Documented** — keep the tracked set small; remove a broken asset with `untrackAsset` (timelocked) | — |
| L-4 | Low | ERC-721 `approve(x, 0)` (token #0) skipped the destination check | **Fixed** — the spender is checked for every amount | `test_approveToUnknownSpenderBlocked_evenAmountZero` |
| L-5 | Low | Anyone could create a vault naming any admin (with guardians they chose) | **Fixed** — the factory caller always becomes the admin | `test_factoryCallerIsAdmin_predictsAddress` |
| I-1 | Info | Co-signature used the same digest as the operator signature | **Fixed** — separate `CoSign(bytes32 executeDigest)` typed data | `test_coSignatureUsesSeparateDigest` |
| I-2 | Info | A stale operation blocked re-scheduling the same data+salt after a panic | **Fixed** — stale operations can be overwritten | `test_panicKillsPoliciesAndPendingChanges_rescheduleWorks` |
| I-3 | Info | `bumpNonce(type(uint256).max)` bricked the policy | **Fixed** — rejected | — |
| I-4 | Info | `untrackAsset` + `setAsset` refilled the limit to full | **Fixed** — assets added after setup start with an empty bucket | `test_assetAddedAfterSetupStartsEmpty` |
| I-5 | Info | Tokens returning `false` consumed a nonce without moving funds | **Fixed** — a `false` return of transfer/transferFrom/approve reverts | `test_tokenReturningFalseReverts` |
| I-6 | Info | Signature did not bind the agent; re-activating a revoked policy revived queued signatures | **Fixed** — `agent` is part of the signed data; `revokePolicy` bumps the nonce | `test_signatureBoundToAgent`, `test_revokePolicyKillsQueuedSignatures` |
| I-7 | Info | No ERC-721/1155 receiver hooks; `transferFrom` into the vault is refused | **Documented** | — |
| I-8 | Info | Validators get no vault argument; an external validator's owner can change its rules outside the vault timelock | **Documented** — validators must key state by `msg.sender` (the vault); prefer immutable validators | — |

### 1b. Upgrade mechanism — second review round

Scope: proxy/UUPS refactor of `EPKVault`, `EPKRegistry`, `EPKVaultFactory`. No critical or high findings.

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| F1 | Medium | Admin could swap the registry (`setRegistry`, 1× delay) for an attacker registry and then install any code | **Fixed** — `setRegistry` removed; the registry is fixed per vault | (function no longer exists) |
| F2 | Medium | Migration functions written with only `reinitializer(n)` were callable by anyone | **Fixed** — upgrades can attach only the release's own `migrate()`, which must also require `msg.sender == address(this)`; `migrate` cannot be scheduled generically | `test_migrationOnlyByTheVaultItself` |
| F3 | Low | Registry version not tied to the code's `vaultVersion()` (allowed downgrades) | **Fixed** — the registry reads the version from the implementation | `test_registryRules` |
| F4 | Low | Factory kept deploying a revoked implementation | **Fixed** — factory requires `registry.isApproved(implementation)` | `test_factoryRefusesRevokedImplementation` |
| F5 | Low | "2× delay" could be shortened by lowering the delay first | **Fixed** — `UPGRADE_DELAY_FLOOR = 2 days` | `test_upgradeDelayFloorAfterLoweringDelay`, `invariant_upgradeNeverFasterThanTheFloor` |
| F6 | Low | Upgrade `data` was a general "call as the vault" channel (nested upgrades, recovery change) | **Fixed** — `scheduleUpgrade(impl, bool withMigration, salt)`: payload is empty or `migrate()` only (superseded by §1c: now `scheduleUpgrade(impl, salt)`, migration always runs) | `test_upgradeOperationDataMatchesHelper` |
| F7 | Low | Proxy could not receive native coins via 2300-gas `transfer`/`send` in a cold transaction | **Fixed** — `EPKVaultProxy.receive()` | `test_vaultAcceptsStipendTransfers` |
| F8 | Low | A compromised registry owner could exhaust the version space | **Fixed** — `MAX_VERSION_STEP = 10_000` per release | `test_registryRules` |
| I1 | Info | Storage snapshot missing; contract size margin small | **Fixed / documented** — `docs/storage-layout/EPKVault-2.0.0.txt`, `extra_output = ["storageLayout"]`; size budget in release rules | — |
| I2 | Info | Codehash pin does not cover EIP-7702 delegated code | **Fixed** — registry rejects code starting with `0xEF` | `test_registryRejectsDelegatedCode` |
| I3 | Info | Compromised admin + approved-but-buggy release = compromise; no rollback | **Documented** (audit, 7-day window, revocation, guardian veto) | — |
| I4 | Info | Pending operations survive upgrades | **Documented** — releases that change scheduling rules bump `epoch` in `migrate()` | — |
| I5 | Info | `initialize` did not reject the vault itself as guardian/recovery | **Fixed** | — |
| I6 | Info | `factory.isVault` is not a trust signal | **Documented** in code and docs | — |
| I7 | Info | Recovery key could execute any ready admin operation | **Fixed** — recovery executes only its own recovery operations | `test_recoveryCannotExecuteAdminOperations` |
| I8 | Info | EIP-712 version fixed; no ERC-5267 | **Documented** (release rule; future work) | — |
| I9 | Info | Upgrade invariant handler lacked delay/migration actions | **Fixed** — handler now lowers the delay, uses migrations and generic scheduling | invariants |

### 1c. Upgrade mechanism — third review round (re-review of the fixed path)

No critical or high findings; the only way for a vault to change its code is an operation created by `scheduleUpgrade`.

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| M-1 | Medium | The documented cumulative-migration pattern read `_getInitializedVersion()` inside a `reinitializer`, where it already equals `n` → steps silently skipped for vaults that skip a release | **Fixed** — base `migrate()` (not overridable) captures the `from` version before calling the release's `_migrate(from)` | `test_skippedReleaseMigrationStillRuns`, `test_stepByStepMigrationRunsEachStepOnce` |
| M-2 | Medium | Docs overstated the takeover threshold: with 2 guardians, a compromised admin plus one absent guardian can replace the honest guardian (shielded op) | **Fixed / documented** — the recovery key can now veto any pending operation; trust model states the real threshold; recommend ≥ 3 guardians + recovery key | `test_recoveryVetoesGuardianReplacementWhenAGuardianIsAbsent` |
| L-1 | Low | Pending operations were not tied to the release they were scheduled under; migrations were optional | **Fixed** — operations record `vaultVersion()`; ordinary ones go stale on upgrade; the migration always runs | `test_pendingOperationsGoStaleAfterUpgrade`, `test_releaseWithoutMigrationCannotBeInstalled` |
| L-2 | Low | A compromised admin could squat the recovery operation's id or poison its target | **Fixed / documented** — recovery operations replace look-alike ordinary operations and cannot be squatted back; poisoning changes are timelocked and vetoable by guardians or the recovery key | `test_recoveryReplacesSquattedOperation` |
| L-3 | Low | The migration caller check depended on release authors | **Fixed** — enforced by the base `migrate()` | `test_migrationOnlyByTheVaultItself` |
| I-a | Info | The vault could be configured as its own signer / validator / co-signer | **Fixed** — rejected | `test_vaultCannotBeItsOwnSignerValidatorOrCoSigner` |
| I-b | Info | Registry: no owner succession, permanent revocation, chained version steps, codehash pin does not cover delegatecall, `0xEF` check vs EOF | **Documented** (§7, §11 of the upgrade architecture) | — |
| I-c | Info | `pause` alone does not stop upgrades | **Documented** — `panic`/`revokeAll` do; monitoring must re-veto | — |
| I-d | Info | `migrate()` runs with the reentrancy lock held | **Documented** in release rules | — |
| I-e | Info | `initialize` did not reject the vault itself as admin | **Fixed** | — |
| I-f | Info | Bytecode figure in docs out of date | **Fixed** (23,271 B) | — |

Residual items for a professional audit / formal verification: storage compatibility of every future release, a formal proof that only `scheduleUpgrade` operations can set the implementation slot, correctness of each release's `_migrate` across skip paths, guardian/recovery liveness game theory, registry-owner key setup, chain-specific `codehash`/`extcodecopy` behaviour.

### 1d. Agent sessions — review round 4

Scope: envelopes, session manager, `openSession`, per-session budgets (commit 05b15ed and follow-ups). The core guarantee held: with a compromised session manager **and** compromised session keys, the vault-wide limit, every session budget and the destination allowlist were never exceeded.

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| F1 | Medium | Envelope ids ≥ 2^64 were truncated when stored, so a session could run on another envelope's calls/budgets and escape "envelope off" | **Fixed** — such ids are rejected | `test_largeEnvelopeIdsAreRejected` |
| F2 | Medium | The session manager could revoke ordinary policies (availability) | **Fixed** — it may close sessions only | `test_managerCannotRevokeOrdinaryPolicies` |
| F3 | Low | Sessions and policies shared one id counter (timelocked follow-ups could hit a session); per-policy timelocked changes could widen a session beyond its envelope | **Fixed** — sessions use ids from 2^128 (`nextSessionId`); `updatePolicy`/`setAgent`/`setCall`/`setPolicyActive` refuse sessions (`IsSession`) | `test_sessionsHaveTheirOwnIdsAndCannotBeWidened` |
| F4 | Low | `disallowCall` on a session silently did nothing | **Fixed** — refused (`IsSession`); narrow the envelope or revoke the session | `test_disallowCallOnASessionIsRefused` |
| F5 | Low | Lowering an envelope's value cap / max TTL did not reach open sessions | **Fixed** for the value cap (applied live); `maxTtl` documented as limiting new sessions (use revoke / envelope off for open ones) | `test_loweringTheValueCapAppliesToOpenSessions` |
| F6 | Low | Re-activating an envelope revived the sessions it had stopped | **Fixed** — envelope `generation` is bumped on every switch-off; older sessions stay dead | `test_reactivatingAnEnvelopeDoesNotReviveSessions` |
| D1 | Design | The admin key could open sessions and so spend instantly | **Fixed** — only the session manager opens sessions | `test_adminCannotOpenSessions` |
| D4 | Design | Sessions could be opened before `finalizeSetup` | **Fixed** | `test_noSessionsBeforeSetupIsFinished` |
| D5 | Design | Session manager could also be admin / guardian / recovery | **Fixed** — roles are kept apart in every setter | `test_sessionManagerRoleSeparation` |
| D2, D3 | Design | A compromised manager can open many sessions (bounded only by the vault-wide limit) and is back after an unpause | **Documented** — playbook: remove the manager (instant) + `panic` or switch the envelope off; envelope-wide aggregate budgets are a candidate for a later release | — |
| D7–D10 | Info | Internal getters (events for operations; SDK hardcodes the EIP-712 name/version), `budgetAvailable` ignores session status, inflows can offset outflows | **Documented** | — |

### 1e. Fifth round (2026-11-08) — adversarial review of everything around the vault

Four separate AI reviewers attacked the vault core, the guard modules, the upgrade path and operations, and
the SDK / website / documentation; every claimed exploit was replayed as a Foundry or unit test before it was
counted. None of them found a way past the vault's own limits and destination checks for the calls the vault
inspects itself.

| ID | Severity | Finding | Status | Test |
|---|---|---|---|---|
| A5-1 | High | DexGuard: a V3 single-pool swap with a price limit may stop early and still charge `amountInMaximum`; on 2.1 vaults the after-batch check could be masked by wrapping the vault's own BNB in the same batch (proof: 30,300 USDT paid for 0.05 WBNB) | **Fixed** in DexGuard: price limit must be 0, wraps are booked. The testnet guard demo runs the fixed guard ([`TESTNET_GUARDS.md`](TESTNET_GUARDS.md)) | `test_v3PriceLimitPartialFillIsRefused`, `test_wrapCannotHideAShortSwap` |
| A5-2 | Medium | Tokens transferred to a router (in releases up to 2.4.1 an allowlisted destination) can be swept by anyone | **Fixed** in DexGuard: no transfers to routers or the wrapped native token. Shown on-chain in the guard demo: step A11 refused with `RecipientNotAllowed` ([`TESTNET_GUARDS.md`](TESTNET_GUARDS.md)) | `test_transferToRouterIsRefused`, `test_transferFromToRouterIsRefused` |
| A5-3 | Medium | The recovery key can veto every timelocked change, including its own replacement: a stolen recovery key can keep a paused vault paused (freeze, not theft) | **Fixed in vault release 2.2.0** (in every release since; on BSC Testnet: [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)): replacing the recovery key is shielded from the current recovery key and waits 3× delay (longer than `recoverAdmin`, not panic-exempt), so a stolen recovery key can delay changes but not freeze the vault, and an honest one that stays awake still beats a compromised admin (exactly: §3.11). A first version (1× delay, panic-exempt) was rejected by an independent re-review: it let a compromised admin out-race an honest recovery key | `test_recoveryCannotVetoItsOwnReplacement`, `test_guardianCanStillVetoARecoveryChange`, `test_honestRecoveryBeatsCompromisedAdmin`, `test_panicCancelsARecoveryChange` |
| A5-4 | Low | An ERC-721 `approve(destination, 0)` (token #0) is not recorded as an allowance and survives the batch | **Fixed in vault release 2.2.0**: every approval is recorded and checked after the batch (an NFT approval fails closed); approvals to address(0) are refused | `test_nftApprovalOfTokenZeroFailsClosed`, `test_erc20AllowanceResetStillWorks`, `test_approvalToZeroAddressIsRefused` |
| A5-5 | Low | DexGuard rounded minimum outputs down (a token with few decimals could lose one whole unit) | **Fixed**: rounding in the vault's favour | `test_minimumOutRoundsUp` |
| A5-6 | Medium (ops) | Watchtower: cannot stop its own removal (shielded by design), panicked only once, could go blind silently on node errors | **Improved**: guardian-removal alarm, panic re-armed after an unpause, alerts on read failures, log-range splitting. Run two Watchtowers on separate hosts | `watchtower/test_watchtower.py` |
| A5-7 | Low (ops) | Watchtower config still pre-approved the cancelled 2.0.1 upgrade | **Fixed**: nothing pre-approved | — |
| A5-8 | Low | ThreatFeed: blockers removable at once; packed / nested addresses not scanned; alone as an envelope guard it lifts `GuardRequired` | **Documented** (contract comments, GUARDS_v2 §2) | — |
| A5-9 | Low | 2.1 vaults call `afterBatch` on every policy validator, so a `validate`-only validator breaks its policy | **Documented**: wrap it in a CompositeGuard with `legacy = true` | — |
| A5-10 | Low | SDK: `signBatch` took the chain id from the RPC; upgrade `status()` ignored vetoes and panics; `watchVault` swallowed errors; error advice could be spoofed by a called contract; `planGuardedSwap` deadline edge case | **Fixed** in SDK 2.0.0-preview.1 | `sdk/test/v2` |
| A5-11 | Low | SDK dependency viem → ws had published advisories (memory disclosure, DoS) | **Fixed**: viem ≥ 2.57.16, `npm audit` clean | — |
| A5-12 | Low (ops) | Registry owner is one hot testnet key; deploy scripts had no network guard | Scripts now refuse anything but test networks; a multisig owner before any mainnet | — |
| A5-13 | Info | Website and docs said "verified on BscScan / Sourcify"; Sourcify has none of the EPK contracts and BscScan could not be checked automatically | Wording changed to what is proven: `verify_evidence.py --build` checks the deployed bytecode against this repository. Explorer verification to be redone | — |

### 1f. Sixth round (2026-12-19 to 2026-12-23) — an outside report and our own second look

Delynith Security reported R6-1 and R6-2 privately under [SECURITY.md](../SECURITY.md) and reviewed the fixes. We
reproduced both with our own tests before fixing them. The rest is ours. No vault held real funds.

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R6-1 | Medium | `EPKRegistry.fastTrack` checked only that a release is a patch of the one listed before it, not that that one is usable: with the owner's and the council's keys, a minor release still in its public window, or revoked, could reach vaults at once inside "its" patch | **Fixed in 2.4.1** — the previous release must be approved at that moment (`PreviousNotApproved`); refined by R7-3 | `test_patchOfAPendingReleaseCannotBeFastTracked`, `test_patchOfAReleaseRevokedInsideItsWindowCannotBeFastTracked` |
| R6-2 | Medium | The cold wallet and the evacuator had to differ from the other roles only when they were set; a role set later could take the same key, and that one key could then evacuate the vault to itself | **Fixed in 2.4.1** — every role setter refuses such a key (`_requireFreeKey`); `evacuate` refuses a cold wallet that triggers itself | `test_separateKeysAreEnforcedBothWays`, `test_triggerKeyIsNeverTheReceivingKey`, `test_overlapFrom240IsHarmlessAfterTheUpgrade` (on the real 2.4.0 code) |
| R6-3 | Low | One address could be both the registry owner and the security council, and so list code and flag it urgent alone | **Fixed in 2.4.1** — refused at creation and in every ownership transfer (`CouncilIsOwner`) | `test_councilCannotBeTheOwner` |
| R6-11 | Medium | Removing or replacing a guardian survives a panic on purpose, and there was no limit on how many could be pending: with a stolen admin key a thief could schedule thousands, each with its own salt, and the guardians had to cancel every one of them within the timelock. One that got through made the thief's key a guardian. The same held for a stolen recovery key and its new admin | **Fixed in 2.4.1** — one pending change per guardian, and one new admin, at a time (`OperationExists`); an address that is no guardian gets no protection from a panic | `test_onlyOnePendingChangePerGuardian`, `test_removingAStrangerDiesWithAPanic`, `test_onlyOnePendingRecovery`, `test_pendingGuardianChangeFrom240` |
| R6-4 | Medium (operations) | With two Watchtowers, as recommended, the slower one took "already cancelled" for a failed cancel and pressed `panic()` | **Fixed in Watchtower 1.2** — it looks in the vault's storage first | two real Watchtowers in `watchtower/test_live.py` |
| R6-5 | Medium (operations) | The Watchtower depended on one node; an event that node left out was never seen, and a signing call without a time limit could stop it from watching | **Fixed in Watchtower 1.2** — several nodes, recent blocks read again from another one, time limits everywhere, unexpected changes checked until they are gone | `RoundTheClock` in `watchtower/test_watchtower.py` |
| R6-6 | Low (operations) | The guardian key was passed to `cast` on the command line, where other programs of the same computer can read it | **Fixed in Watchtower 1.2** — signed inside the process; an encrypted keystore is supported | `Signing` in `watchtower/test_watchtower.py` |
| R6-9 | High (operations) | A second reviewer attacked the new Watchtower before its release, three times, and proved about 45 weaknesses with small programs. The gravest: a node one block behind caused a false `panic()`; floods of changes, or of attempts to remove the Watchtower itself, kept it busy; one node could hide an event; one key on two chains mixed up its transaction numbers; retries grew longer than a timelock; a stuck cancel blocked the panic | **Fixed before release** (Watchtower 1.2): each has a test, and a real run on a local chain includes a flood | `RoundTheClock` in `watchtower/test_watchtower.py`, `watchtower/test_live.py` |
| R6-10 | Medium | The SDK's new vault check could turn a failed read into a statement ("no cold wallet") and missed that a node had dropped old events | **Fixed before release** — it throws instead | `sdk/test/v2/lifecycle.test.ts` |
| R6-7 | Info | Guides, the SDK example and the website said "at most X per day"; the limit is a bucket that refills, so up to twice the limit can leave within the first window (correct in SPEC §6) | **Fixed** in the texts; the SDK's vault check warns when a limit does not protect the balance | — |
| R6-8 | Info | The GitHub security job was green although Aderyn could not be installed and Mythril failed on every run; only Slither had really run | **Fixed** — the job runs Slither and compares its findings with the explained ones; the other two were removed. No text had claimed results from them | `scripts/v2/check_slither.py` |

Open for the independent auditor: how far the co-signer must be kept apart from the other roles. The vault refuses only
itself, the cold wallet and the evacuator as co-signer; the admin, the recovery key, a guardian, the session manager and
even a policy's own signer are accepted. A co-signer adds a second approval only if it is an independent key on another
machine; the batch still needs the operator's signature, and the limits hold either way. The SDK's `getVaultHealth`
reports such overlaps.

### 1g. Seventh round (2026-12-23) — our own audit before the independent one

Three reviewers with separate copies of the code, plus our own reading, Slither and long random attacks (1,350,000 actions on
the vault, 675,000 on guarded swaps). Every finding below was reproduced with a test before it was fixed. No way was found to
take money beyond the limits; no vault held real funds.

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R7-1 | High where an evacuator is set (off by default) | Every `evacuate` ended all pending changes, also the removal of the key that called it: one stolen evacuator key could keep a vault frozen for good (tracked assets were safe in the cold wallet) | **Fixed**: the admin or any guardian removes the evacuator at once | `test_stolenEvacuatorIsRemovedAtOnce`, `test_stolenEvacuatorEndsChangesOnlyUntilItIsRemoved` |
| R7-2 | Medium | The same with a stolen recovery key: it could end its own replacement (A5-3 was open again) | **Fixed**: that one change outlives the evacuations of the recovery key | `test_stolenRecoveryKeyCannotEndItsOwnReplacement`, `test_panicAndTheAdminStillEndAReplacementOfTheRecoveryKey` |
| R7-3 | Medium | The urgent path was closed while the release listed last was waiting or revoked: a feature release in its public week, a revoked bad patch, or junk listed with a stolen owner key delayed an urgent fix by 7 days | **Fixed**: releases are listed by number, one revoked inside its window gives its number back, and the council names the base of a patch | `test_urgentFixWhileAFeatureReleaseWaits`, `test_correctionOfARevokedPatchIsStillUrgent`, `test_baseMayBeRevokedBeforeTheFixIsFlagged`, `test_junkReleasesDoNotBurnVersionNumbers` |
| R7-4 | Low | The length check of the `isUrgent` answer looked at the call before it, so an empty answer counted as "urgent" (our registry always answers properly) | **Fixed** | `test_emptyAnswerIsNotUrgent` |
| R7-5 | Medium | A router had to be a destination, so a payments key without a guard could send tokens to it, where anyone takes them (A5-2 was fixed only inside DexGuard) | **Fixed**: spenders are a list of their own and never receive a transfer | `test_aSpenderNeverReceivesATransfer` |
| R7-6 | Medium | Swaps there and back in one batch cost the daily limit only their loss: a stolen trading key could burn the whole limit as slippage (99,276 of 100,000 in a test, instead of about 1,000) | **Fixed** in DexGuard: a batch never buys back what it has sold. Guards are immutable: a vault from an older release needs a new one (`getVaultHealth`: `old-guard`) | `test_thereAndBackIsRefused`, `test_nativeAndWrappedCountAsOne`, `test_lossUntilTheLimitIsUsedUp` |
| R7-7 | Low | A swap path off the word boundary hid a blocked token from ThreatFeed | **Fixed** in DexGuard | `test_misalignedPathIsRefused` |
| R7-8 | Low | Behind a CompositeGuard a legacy validator with state counted all vaults, and strangers, as one | **Fixed**: called read-only | `test_legacyChildThatWritesIsRefused` |
| R7-9 | Low | A tracked token that cannot say its balance stopped "evacuate everything" without being named; it stops every batch until it is untracked | **Named** by the evacuation; the rest is documented (§3) | `test_E9_tokenWithoutABalanceIsNamedAndCanBeLeftOut` |
| R7-10 | Low | ERC-404 hybrids: an approval of one NFT outlives the batch unseen | **Documented** as not supported | — |
| R7-11 | Low | One guardian plus the recovery key can protect each other from removal | **Documented** (§3.5) | — |
| R7-12 | Info | Evacuation before the end of the setup; unblocks that never lapse; small numbers (up to 2³²) blocked as addresses; a price exactly at its bound; the mainnet script did not look for Safe modules and wrote its record before the transactions were mined | **Fixed** | `test_noEvacuationBeforeTheSetupIsFinished`, `test_forgottenUnblockLapses`, `test_smallNumbersCannotBeBlocked`, `test_multisigsWithModulesAreRefused` |
| R7-13 | High (operations) | Watchtower: with the admin key alone, thousands of cheap events in a few blocks made the nodes refuse the event list, and a change hidden among them was never seen | **Fixed**: the events that matter are then asked for alone, down to single blocks; the flood itself raises an alarm | `test_a_flood_of_cheap_events_hides_nothing`, `test_what_is_due_is_done_even_when_no_events_can_be_read` |
| R7-14 | High (operations) | Watchtower: one lying node kept it busy with invented events, and the cancel never went out | **Fixed**: cancels come first, each node gets its turn, two nodes are believed before one | `test_new_inventions_on_every_read_do_not_delay_a_cancel`, `test_a_node_that_invents_events_is_not_believed_alone`, `test_a_full_list_loses_nothing` |
| R7-15 | High (operations) | Watchtower: it believed a single node that said "mined": "STOPPED" was reported, nothing was cancelled, and all later transactions waited behind a gap | **Fixed**: two nodes must confirm, and a wrong transaction number heals | `test_mined_only_when_a_second_node_says_so`, `test_a_wrong_nonce_heals` |
| R7-16 | Medium (operations) | Watchtower: one node answering "nonce too low" cost up to 20 transactions for one cancel | **Fixed** | `test_one_node_saying_nonce_too_low_costs_nothing` |
| R7-17 | Medium (operations) | Watchtower: the second look at older blocks left out the node in use, which may be the only one that serves events | **Fixed** | `test_the_only_node_with_events_is_read_again_too` |
| R7-18 | Low (operations) | Watchtower: a node that answers drop by drop left a thread and a connection behind every time | **Fixed** | `test_a_dripping_node_leaves_nothing_behind` |

**The fixes were attacked again the same day**, by reviewers who had not written them. R7-19 to R7-25 were never released; most of R7-26 to R7-30 is older than this round:

| ID | Severity | Finding in the first version of the fixes | Status | Regression test |
|---|---|---|---|---|
| R7-19 | Medium | R7-1 was first fixed by letting an evacuation of a paused vault end nothing. A thief with the admin key could then pause first and keep a scheduled redirect of the cold wallet alive | **Fixed**: every evacuation ends everything again; only when the recovery key itself evacuates does its own replacement go on (changes of guardians always do, see R7-38) | `test_evacuationOfAPausedVaultEndsEverythingToo`, `test_nothingElseOutlivesAnEvacuation`, `test_recoveryKeyAloneHoldsOutUntilTheNewAdmin` |
| R7-20 | Low | Behind the new CompositeGuard a legacy validator without code (self-destructed, or an EIP-7702 delegation taken back) allowed everything | **Fixed**: it refuses everything | `test_legacyChild` |
| R7-21 | Low | A revoked release that had been installed gave its number to other code, which those vaults could never install | **Fixed**: only a release revoked inside its window gives its number back | `test_numberOfAUsableReleaseIsNeverReused` |
| R7-22 | Low | A waiting feature release built before an urgent fix can be installed after it | **Release procedure** ([`FAST_TRACK_v2.md`](FAST_TRACK_v2.md)): revoke it before the fix is flagged | — |
| R7-23 | Low | `latestRelease` keeps naming junk that was listed once | **Fixed** for readers: `allReleases`, used by the SDK | `test_everyListedReleaseCanBeRead` |
| R7-24 | Low | The mainnet script recorded contracts without comparing their code | **Fixed** | `test_onlyThisCodeIsRecorded` |
| R7-25 | Info | Wrapping under DexGuard needed the wrapped token as a destination | **Fixed**: `deposit()` on a spender | `test_wrapWithDepositNeedsNoPayee` |
| R7-26 | High (operations) | Watchtower: the node in use still decided too much alone. By claiming to be ahead or behind, naming a wrong transaction number, or answering slowly it could keep a change alive past a one-hour timelock, or make the Watchtower say "STOPPED" and forget it | **Rebuilt**: every node is read for itself, and nothing is a fact before two nodes say it | `test_a_node_that_is_ahead_cannot_block_with_a_wrong_number`, `test_a_number_that_is_too_low_blocks_nothing`, `test_a_node_that_takes_its_time_holds_nobody_up`, `test_stopped_is_said_only_when_two_nodes_know` |
| R7-27 | High (operations) | Watchtower: with the admin key alone, hundreds of changes scheduled and ended at once delayed the answer to a real one by about a second each | **Fixed**: the vault is asked about up to 50 changes in one request | `test_dead_changes_do_not_hide_the_living_one` |
| R7-28 | Medium (operations) | Watchtower: changes were lost when one node's part of the list was full, and one block with more changes than a node lists stopped all reading | **Fixed**: each node is read on from where it was, and a block that cannot be listed is named and passed | `test_looking_back_waits_for_a_node_whose_list_is_full`, `test_what_did_not_fit_is_read_again_after_a_failure`, `test_a_block_full_of_changes_does_not_stop_the_reading` |
| R7-29 | Medium (operations) | Watchtower: one node could make the guardian pay for invented changes, or raise the gas limit until it could not pay at all | **Fixed** | `test_one_node_neither_empties_nor_starves_the_guardian` |
| R7-30 | Medium (operations) | Watchtower: an execution the other nodes could not know yet was dropped; one wrong time stamp ended the look into the past; a flood delayed the alarms a person must act on; a redirect or a late connection left threads behind; a wrong clock stopped the retries | **Fixed** | `test_an_execution_the_other_nodes_cannot_know_yet`, `test_each_node_is_asked_how_far_to_look_back`, `test_what_matters_most_is_delivered_first`, `test_a_node_that_sends_us_elsewhere`, `test_a_clock_that_was_wrong` |
| R7-31 | Medium (operations) | Watchtower: with a stolen recovery key, three `recoverAdmin` in an hour made it press `panic()`, which ended the approved replacement of that very key, again and again | **Fixed**: a proposed new admin is cancelled, but never a reason for a panic | `test_a_stolen_recovery_key_cannot_use_it_to_stay` |

**And once more** (Watchtower only; found by a third reviewer with a laboratory in virtual time, all in code that was never released
or, where noted, in 1.2 as well):

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R7-32 | High (operations) | One node could name the thief's own transaction before it was mined, or repeat a reported change with false blocks: the real event then counted as handled, or its entry was replaced again and again, and it was never cancelled | **Fixed**: every event remembers who reported it; one node never marks anything as done and never replaces anything | `test_an_event_announced_before_it_happens`, `test_one_node_cannot_replace_what_others_reported` |
| R7-33 | High (operations) | A block number of thousands of digits from one node stopped every poll; made-up future blocks used up the time for the real change | **Fixed** | `test_an_absurd_number_stops_nothing`, `test_made_up_blocks_do_not_hold_up_the_look` |
| R7-34 | High (operations, no attacker) | After about a day off it stayed blind for good | **Fixed**: the present first, then what is missing | `test_off_for_two_days` |
| R7-35 | Medium (operations) | The alarm that this very guardian is being removed could drown in others; alarms on one node's word could bury real ones; Telegram's limit lost alarms | **Fixed** | `test_the_removal_of_this_guardian_is_said_first_and_again`, `test_what_one_node_alone_says`, `test_a_channel_that_asks_for_patience` |
| R7-36 | Medium (operations) | A wrong clock, or honest nodes that had run into their request limit, left one lying node to decide alone | **Fixed** | `test_a_wrong_clock_hands_nothing_to_one_node`, `test_a_node_with_too_many_requests_is_not_gone` |
| R7-37 | Medium (operations) | A failure of one second put a node aside for ten minutes; a block padded beyond the size limit was only reported; the look into the past ended too early with a false all-clear; the state grew without end | **Fixed** | `test_a_short_failure_is_a_short_rest`, `test_a_block_full_of_changes_does_not_stop_the_reading`, `test_looking_back_through_one_node_is_no_all_clear`, `test_the_state_does_not_grow_without_end` |

**A fourth look at the whole** (contracts, SDK, scripts, documents; reviewers who had seen none of the reports above, and a second
group that tried to refute what they found). In the contracts no theft and no way around a limit was found; the texts promised more
than the code does:

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R7-38 | Medium (documents) | "One evacuation does it" (§3.11 and three other places) was wrong: the replacement of a guardian outlives an evacuation, as it outlives a panic. A recovery key that followed the text lost the race against a stolen admin key | **Corrected** everywhere, with the step in the emergency guide ([`INTEGRATION_v2.md`](INTEGRATION_v2.md) §7) | `test_anEvacuationDoesNotEndAGuardiansReplacement`, `test_recoveryKeyAloneHoldsOutUntilTheNewAdmin` |
| R7-39 | Medium (documents) | "`panic` ends every pending change" was wrong in the same way: changes of guardians and `recoverAdmin` go on | **Corrected** everywhere | `test_aPanicDoesNotStopRecoverAdmin` |
| R7-40 | Low (documents) | §3.5 and §3.6 understated what two stolen keys can do together | **Rewritten**, with the advice of three guardians | — |
| R7-41 | Low | A token that answers `transfer` with a number instead of `true` could be paid with, but not evacuated, and it stopped "evacuate everything" without being named | **Fixed**: the same rule for both | `test_E9_tokenThatAnswersWithTheAmount` |
| R7-42 | Low (documents) | Native coin that is not tracked is not evacuated | **Said**, and `getVaultHealth` warns (`untracked-native`) | `test_untrackedNativeCoinStaysBehind` |
| R7-43 | High (operations) | Watchtower: the exception of R7-31 also covered a new admin scheduled with the **admin** key. A thief could hide a change behind any number of those, each cancelled one by one, without a panic | **Fixed**: only the recovery key's own new admin is the exception; the vault says which it is | `test_a_new_admin_scheduled_with_the_admin_key_is_a_change_like_any_other`, `test_the_same_new_admin_again_and_again` |
| R7-44 | Medium (SDK) | The vault check could not run on opBNB nodes for vaults with guards, and took a node's internal error for "this guard has no old rules" | **Fixed**: only a contract's own answer counts, an error of the node stays an error | `sdk/test/v2/node.test.ts` |
| R7-45 | Medium (SDK) | The vault check said nothing about what it had not looked at (policies above 50, envelopes above 9, no known router), missed that a payment key is also the admin or a guardian, and did not call an urgent fix urgent on older registries | **Fixed** | `sdk/test/v2/lifecycle.test.ts` |
| R7-46 | Medium (SDK) | It advised `addSpender` to vaults whose release does not know it: the change waits out the timelock and fails | **Fixed**: "upgrade first", and `VaultAdmin` refuses to schedule it | `sdk/test/v2/node.test.ts` |
| R7-47 | Low (SDK) | A panic sent with a wallet on another chain "succeeded" there and stopped nothing; the state of an upgrade said "ready" when it had expired, and "not scheduled" when a node had dropped the event; `planGuardedSwap` refused trades the guard would accept | **Fixed** | `sdk/test/v2/node.test.ts` |
| R7-48 | Low (scripts) | The mainnet script took an account that borrows a Safe's code (EIP-7702), or a Safe with a transaction guard, for a sound multisig, and could write down a registry prepared by somebody else. Whether an address is a genuine Safe it cannot prove | **Fixed**, and the rest is a step for people ([`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md)) | `test_anAccountWithBorrowedCodeIsNoMultisig`, `test_multisigsWithAGuardAreRefused`, `test_theAddressesFollowFromTheDeployer` |
| R7-49 | Low (scripts) | The checks of a release passed although an address written into the code was somebody else's, could not fail at all, or passed with a transaction that never existed; a rehearsal on a test network overwrote the real record | **Fixed** | — |
| R7-50 | Medium (operations) | Watchtower: a node that had used up its quota was recognised only by some wordings ("request limit reached" was not one of them). After ten minutes it counted as dead, and if two honest nodes were in that state, the third alone was believed (R7-36 was open again for them) | **Fixed**: any answer about a limit keeps a node alive | `test_a_node_with_too_many_requests_is_not_gone`, `test_a_limit_on_requests_is_told_from_a_limit_on_blocks` |

**A fifth look** (again reviewers who had seen none of the reports, again a second group that tried to refute them; the Watchtower
also with random attacks in virtual time). In the contracts nothing but comments was wrong; in the Watchtower one lying node still had a way:

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R7-51 | High (operations) | Watchtower: if for one moment only the lying node answered, it could set the chain's time years ahead for good. From then on every change counted as expired and was never cancelled | **Fixed**: one node's word never moves the time beyond this computer's clock, and nothing is kept | `test_one_moment_alone_does_not_give_a_node_the_time`; hours of chance with a thief, a lying node and sudden restarts now run with every test: `watchtower/test_random.py` |
| R7-52 | High (operations) | Watchtower: junk behind the call data of dead changes kept it busy hashing (about 7 to 15 s for a megabyte) while the real change waited | **Fixed**: long data is not hashed. Whether a change removes this very guardian is read from the vault, not from the event. More than 1,000 unanswered changes are a reason for a panic | `test_junk_behind_a_call_is_not_hashed`, `test_junk_does_not_hide_the_removal_of_this_guardian`, `test_a_crowd_of_changes_is_a_reason_for_a_panic` |
| R7-53 | Medium (operations) | Watchtower: a node that said "failed" made a panic that had worked count as failed; it was pressed again every minute | **Fixed**: what enough nodes confirm in the end counts | `test_a_panic_that_one_node_denies_is_not_pressed_again` |
| R7-54 | Medium (operations) | Watchtower: on the very first poll one node alone could set the block it starts from, and older changes were never found | **Fixed**: put right as soon as enough nodes say where the chain is | `test_the_first_block_is_not_one_nodes_word` |
| R7-55 | Medium (operations) | Watchtower: after an earlier panic the removal of this guardian was treated like an ordinary change | **Fixed** | `test_a_removal_of_this_guardian_after_an_earlier_panic` |
| R7-56 | Medium (operations) | Watchtower: an approval stayed valid after it had been used, so a thief with the admin key could repeat it, for example an unpause | **Fixed**: an approval is for one time | `test_an_approval_is_for_one_time` |
| R7-57 | Medium (operations, no attacker) | Watchtower: a block that could not be listed for a moment was asked for for ever, and could make every node count as failed later | **Fixed** | `test_a_block_that_could_be_listed_later_is_forgotten` |
| R7-58 | Low (operations) | Watchtower: a node back after a day could bring an answered execution back; one voice raised the gas price to the cap; a panic only one node had seen was reported as done; slow nodes held up the answer for 20 s; a dead node was not named | **Fixed** | `test_an_execution_is_answered_once`, `test_one_voice_does_not_raise_the_price`, `test_a_panic_that_only_one_node_has_seen_is_pressed_again`, `test_two_slow_nodes_do_not_hold_up_the_answer`, `test_a_node_that_is_gone_is_named` |
| R7-59 | Medium (SDK) | The vault check never saw a session (it counted from the wrong number; R7-45 was fixed only against its own test), and with another copy of viem in the project it could not run at all | **Fixed**, checked on live vaults | `sdk/test/v2/lifecycle.test.ts`, `sdk/test/v2/node.test.ts` |
| R7-60 | Low (SDK) | `EPKVaultClient` still sent with a wallet on another chain; a node without old events could still make "nothing is waiting" out of a missing change; a batch sent right after another one could run out of gas; a stolen session manager could not be removed at once | **Fixed** | `sdk/test/v2/node.test.ts`, `sdk/test/v2/lifecycle.test.ts` |
| R7-61 | Low (scripts) | The mainnet script accepted a council whose quorum contains a quorum of the owner, and a Safe whose fallback handler is the registry (any stranger could then act for it) | **Fixed** | `test_theSamePeopleCannotActForBoth`, `test_aSafeWhoseHandlerIsTheRegistryIsRefused` |
| R7-62 | Low (documents) | Missing from §3: what a stolen admin key can do without a recovery key, and a stolen recovery key while the guardians sleep. "At most the limit per window" was still said in two places | **Corrected** | — |

**The last round** looked only at what had changed since the fifth look, by reviewers who had not written it, with a second one trying to refute every finding. Contracts, scripts and documents: nothing serious. The Watchtower: three serious findings, two of them made by the fixes of the fifth look. After that only the repaired places were checked again, by one more reviewer and by hundreds of fixed sets of lies, which found R7-70 and the second halves of R7-64, R7-65 and R7-66:

| ID | Severity | Finding | Status | Regression test |
|---|---|---|---|---|
| R7-63 | High (operations) | Watchtower: a lying node that named a low block number shut out both honest nodes for good as soon as one of them had missed a single poll. Nothing was cancelled any more, also after a restart | **Fixed**: only two nodes that are up to date move the limit for believable block numbers, and two that agree beyond it are right whatever a third one says | `test_a_low_block_number_does_not_shut_out_the_honest_nodes` |
| R7-64 | High (operations) | Watchtower: while one honest node was at its limit or down, the lying one could keep every cancel and panic from being mined: with a gas price of 1 wei (made by the fix of R7-58), or with "nonce too low" at the same moment | **Fixed**: the sending of transactions was written anew (R7-70) | `test_a_low_price_and_one_voice`, `test_a_used_number_and_a_lie_about_the_price` |
| R7-65 | High (operations) | Watchtower (made by the fix of R7-56): an approved change that the owner had carried out could be reported again hours later, by a slow node, after a restart or after a reorganisation, and then counted as unapproved: a panic against the owner | **Fixed**: an answered execution is remembered, approved ones too | `test_an_approved_change_is_never_held_against_the_owner`, `test_a_reorganisation_with_another_execution` |
| R7-66 | High (operations) | Watchtower (R7-56 was fixed only in part): a thief who carried out an approved change and scheduled exactly the same again in the next transaction could have the second one taken for the approved one. No lying node was needed | **Fixed**: when an approval is used up, every scheduling that is not older than the execution, or not the only one, is checked in the vault | `test_an_approved_change_scheduled_again_at_once`, `test_the_first_scheduling_was_never_seen`, `test_an_approved_change_carried_out_twice` |
| R7-67 | Medium (operations) | Watchtower (made by the fix of R7-52): with one honest node away, a lying one could turn the alarm "this guardian is being removed" into an ordinary one, and make it pay for cancels the vault refuses. When a second node confirmed the removal only later, the panic did not come | **Fixed**: on a draw the call itself decides, no node can change that; the panic comes with the confirmation | `test_who_is_being_removed_is_no_nodes_word`, `test_the_panic_for_its_own_removal_comes_when_it_is_confirmed` |
| R7-68 | Medium (operations) | Watchtower: a stolen recovery key and a lying node that reported its new admin as the admin key's, before it was mined, led to a panic, which ends the replacement of that recovery key | **Fixed**: until two nodes or the vault say otherwise it is taken for the recovery key's: cancelled, not counted | `test_who_scheduled_it_is_only_a_nodes_word` |
| R7-69 | Medium (SDK) | `getPendingOperations` failed on ordinary public nodes for a vault with some hundred changes in its history: a thief with the admin key could cause that for little gas, just when a guardian needs the list. It failed loudly, it never said "nothing is waiting" | **Fixed**: read in batches, each at the newest block | `sdk/test/v2/node.test.ts` |
| R7-70 | High (operations) | Watchtower: a lying node that named wrong transaction numbers and called everything mined could keep every cancel from being mined while the other honest node was away. Found by trying out hundreds of fixed sets of lies; the first repair of it was beaten again by a reviewer | **Fixed** by writing the sending anew instead of repairing it further: every node is believed about itself only, and gets the transaction with the number and the price it names, until it says itself that this one was mined. A cancel that one node denies costs one or two transactions per try, not up to thirty | `test_a_wrong_number_that_one_node_calls_mined`, `test_other_low_numbers_every_time_and_a_moment_of_limits`, `test_a_denied_cancel_is_not_paid_for_again_and_again`, `watchtower/test_random.py` |
| R7-71 | Low | A node that stands still was not named; the help for `NotTimelocked` advised a pause against a stolen evacuator, which does not stop it; the README said that a panic for more than 1,000 changes needs one that is still waiting | **Fixed** | `test_a_node_that_stands_still_is_named` |

Known and left as they are, because every remedy would give a lying node more power: as long as only one honest node gives usable answers (the others lie, fail or have reached their request limit), an unapproved execution and the removal of this very guardian lead to alarms only, and the repetition of an approved change whose execution the lying node hides may not even be noticed; the panic or the cancel comes when a second honest node is back; with only two nodes left a lie can cost gas for some needless cancels (one or two per try); while the whole chain stands still for more than ten minutes, a lying node that goes on alone is believed until it moves again; a lying node at the very first start, while an honest one is missing, can make a change the owner carried out in the half hour before look new, so list it in `expected`.

## 2. Verified as sound by the review

- No path around `onlyTimelocked`: a delegatecall leads only to the vault's own emergency module, an immutable of the same release, and in an upgrade to the approved release's own migration; `execute`/`setCall` reject the vault as target; `execute` and `executeScheduled` share one reentrancy lock; timelocked functions make no external calls.
- Tracked-asset list cannot change during `execute`, so before/after balance arrays always line up.
- Bucket math: available never exceeds `maxPerWindow`, no overflow, rounding favours the vault; `lowerAssetLimit` cannot increase what can be spent.
- Signatures: EIP-712 domain includes chain id (recomputed after a fork) and the vault address; per-policy nonces; high-s rejected; no replay across vaults or chains.
- Guardians have no function that moves funds or loosens rules.
- Factory: CREATE2 salt bound to the caller; the address commits to all constructor arguments.

## 3. Residual risks and design limitations

1. **Generic calls**: only `transfer`, `transferFrom`, `approve`, `increaseAllowance`, `setApprovalForAll` are inspected. Any other allowlisted `(target, selector)` can direct its effect anywhere (swaps with a `to` argument, lending `withdraw(…, to)`, bridges, `Permit2.approve`, ERC-777 operators, multicall routers). For tracked assets the outflow limit still bounds the loss. **Allowlist such calls only with a validator that checks their arguments.**
2. **Only the vault's own balances of tracked assets are measured**: positions in other tokens (aTokens, LP/vault shares), debt, untracked tokens and NFTs are not limited. Track every asset the vault holds.
3. **Net accounting per batch**: inflows in the same batch offset outflows, so trades there and back cost the limit only their loss. DexGuard refuses to buy back what a batch has sold; a validator of your own must do the same. An asset in the middle of a chain is netted out, whatever its own limit. Tokens with privileged movers (issuer seizure, blacklist burns, rebasing) move funds outside the vault's control.
4. **`coSignAbove` applies per `execute`**: a payment can be split into several calls; only the window limit bounds the total.
5. **Colluding guardians, or a guardian with the recovery key**: they can protect each other from removal and keep the vault frozen. Two guardians alone can do no more than that. A guardian **with the recovery key** can take the vault over if no other guardian cancels `recoverAdmin` within 2× delay (the admin cannot cancel it); so can the recovery key alone if no guardian is awake (§3.11). The admin can still evacuate the tracked assets, if a cold wallet was registered before. Choose guardians on independent infrastructure.
6. **The admin key, alone or together with another key**. A takeover takes at least one delay, is visible in the timelock and leaves time to evacuate; a freeze is immediate:
   - *alone, in a vault without a recovery key*, lost **or stolen**: nobody can give the vault another admin. A thief presses `panic` and ends every change that would unpause it; the vault is frozen for good. Only the tracked assets can be saved, with a copy of the admin key or an evacuator, and only if a cold wallet was registered. **Always set a recovery key.**
   - *with one guardian*: a guardian cannot cancel its own replacement, so in a vault with **two** guardians this is enough, unless the recovery key (or a third guardian) cancels the replacement of the other guardian within one delay, each time. If that other guardian sleeps, the recovery key alone does not win: the stolen guardian vetoes `recoverAdmin`, and after 3× delay the recovery key is replaced. It can only save the tracked assets. **Use at least three guardians.**
   - *with the recovery key*: guardians can veto every change, but nobody can give the vault an honest admin again. It stays frozen.
   - *with all guardians*: rules can be loosened after the delay.
   - A lost admin key with a rogue guardian that vetoes the recovery leaves the vault stuck.
7. **Before `finalizeSetup`** the admin has instant full control of the configuration (no funds can move yet, also not by an evacuation). Operations scheduled during setup still run after it.
8. **After a panic every policy is dead** for good; re-creating policies, agents and calls takes at least one delay.
9. **An agent can front-run a panic** and spend what is left in the current window.
10. **One operator key shared across vaults** means one compromise hits all of them (each within its own limit).
11. **A stolen recovery key can make itself admin** after 2× delay, before it can be replaced: a guardian must cancel its `recoverAdmin`, the admin cannot. If no guardian is awake, evacuate (this needs a registered cold wallet). **It can also veto changes until it is replaced**, which takes 3× delay (and one more for the unpause, if it evacuated shortly before); evacuations it starts meanwhile end other ordinary changes, not this one. (After cancelling the newest of several replacements, schedule it again: only the one scheduled last is protected.) The other side of this: a thief with the admin key can schedule a replacement too, and the recovery key alone cannot stop it. With no guardian awake it wins only if it starts `recoverAdmin` (2× delay) within one delay **and ends within every delay what the thief schedules meanwhile**: a shorter delay, a guardian of the thief's own, or a role for the proposed new admin would otherwise decide the race. An evacuation (it needs a registered cold wallet) ends the ordinary changes; **every pending removal or replacement of a guardian needs its own `cancel`**, at most one per guardian. A guardian that is awake stops all of it, except its own replacement: that takes another guardian or the recovery key.
12. **`revokeAll` does not stop a compromised session manager**: it can reopen sessions in the new epoch — remove it with `setSessionManager(address(0))` (instant).
13. **An already-pending loosening can undo an instant tightening** of the same setting once its delay passes: cancel pending operations (or `panic`) when tightening in an incident.
14. **An asset that is untracked and tracked again** brings its old session budgets back: set them to 0 first.
15. **A tracked token that cannot say its balance** stops every batch until it is untracked; ERC-404 hybrids are not supported ([SPEC §10](SPEC_v2.md)).

## 4. Test evidence

Commands (Foundry 1.5.1, solc 0.8.24, via-IR):

```bash
forge test
forge test --match-path "test/v2/*"
FOUNDRY_PROFILE=coverage forge coverage --ir-minimum --match-path "test/v2/*" --report summary
```

Results on 2026-12-24 (release 2.4.2, the code recorded in `deployments/release-2.4.2.json`):

- All contracts: **299 tests, all pass**; 3 of them (DexGuard on a fork) need a BSC Testnet RPC and are skipped without one.
- Vault core: 65 unit and fuzz tests (`test/v2/EPKVault.t.sol`); fuzz tests at 257 runs each, including `testFuzz_compromisedOperatorCannotDrain` (operator signer, agent and co-signer all compromised).
- Agent sessions: 24 unit tests + 3 stateful invariants with a compromised session manager and compromised session keys (`test/v2/EPKVault.sessions.t.sol`).
- Upgrade mechanism: 27 unit/fuzz + 2 stateful invariants + 1 cross-release upgrade test (`test/v2/EPKVault.upgrade.t.sol`), see [EPK_V2_UPGRADE_ARCHITECTURE.md §10](EPK_V2_UPGRADE_ARCHITECTURE.md#10-test-evidence). A vault on the real 2.4.0 code upgrades with every storage slot unchanged: 5 tests (`test/v2/EPKVault.upgrade240.t.sol`), and so does one on the real 2.4.1 code: 3 tests (`test/v2/EPKVault.upgrade241.t.sol`).
- Emergency evacuation: 39 tests — attacks E1–E11, separate keys both ways, stolen recovery and evacuator keys, and the size guard (`test/v2/EPKVault.evacuation.t.sol`).
- Fast track for urgent patches, and the council never the owner: 30 tests (`test/v2/EPKRegistry.fastTrack.t.sol`).
- Spenders (contracts that may take tokens but never receive them): 5 tests (`test/v2/EPKVault.spender.t.sol`).
- Reentrancy and native transfers: 5 tests (`test/v2/EPKVault.reentrancy.t.sol`); test vs production clocks: 7 tests (`test/v2/EPKChains.t.sol`).
- Mainnet deployment script: 11 tests (`test/v2/DeployMainnet.t.sol`).
- Around the contracts: 216 Watchtower tests, one of them two real processes against a vault on a local chain and 10 of them hours of chance in virtual time; 37 SDK tests, one of them the whole life of a vault.
- Guard modules: DexGuard 11 unit + 22 with a vault + 8 from the fifth review + 5 on round trips + 3 stateful invariants (+3 fork tests, skipped without an RPC); ThreatFeedGuard and CompositeGuard 16.
- v2 stateful invariants of the vault: 4 passing, 64 runs × depth 60 (3 840 attacker actions each), with a check that the attacker achieved successful executions in every run:
  - `invariant_outflowNeverExceedsTheLimit`
  - `invariant_noAllowanceSurvives`
  - `invariant_attackerGetsNothing`
  - `invariant_onlyAllowlistedDestinationsReceive`
- Static analysis: Slither 0.11.6 reports 31 results on `contracts/v2/`: 29 in the emergency module and the storage layout it shares with the vault, 2 in the vault's role setters. Each is explained in [SLITHER_TRIAGE.md §2e–§2h](SLITHER_TRIAGE.md), and CI fails on any other. Reentrancy and native-transfer proofs are in `test/v2/EPKVault.reentrancy.t.sol`.
- Coverage (v2 tests, `--ir-minimum`): see section 5.

## 5. Coverage

`FOUNDRY_PROFILE=coverage forge coverage --ir-minimum --match-path "test/v2/*" --no-match-path "*fork*" --no-match-contract DeployMainnetTest --no-match-test test_vaultKeepsAtLeast100BytesUnderEIP170 --report summary`, on 2026-12-24 (release 2.4.2; the size guard and the mainnet script's tests are left out: the coverage profile builds other bytecode, without the optimizer, so the vault is far over the EIP-170 limit there and is not the recorded code, by design):

| File | Lines | Statements | Branches | Functions |
|---|---|---|---|---|
| `contracts/v2/EPKVault.sol` (with the emergency module) | 96.08% (589/613) | 94.19% (811/861) | 82.35% (140/170) | 100% (108/108) |
| `contracts/v2/EPKRegistry.sol` | 97.30% (72/74) | 96.19% (101/105) | 84.00% (21/25) | 100% (13/13) |
| `contracts/v2/EPKVaultFactory.sol` | 100% (17/17) | 95.00% (19/20) | 50.00% (1/2) | 100% (5/5) |
| `contracts/v2/EPKChains.sol` | 100% (5/5) | 100% (7/7) | — (0/0) | 100% (1/1) |
| `contracts/v2/guards/DexGuard.sol` | 97.33% (219/225) | 96.83% (336/347) | 84.93% (62/73) | 100% (30/30) |
| `contracts/v2/guards/ThreatFeedGuard.sol` | 97.33% (73/75) | 89.72% (96/107) | 50.00% (11/22) | 87.50% (14/16) |
| `contracts/v2/guards/CompositeGuard.sol` | 93.75% (30/32) | 95.56% (43/45) | 87.50% (7/8) | 100% (8/8) |

With via-IR + `--ir-minimum`, Foundry's source maps under-report some branches ; the uncovered remainder is mostly defensive `revert` paths (e.g. zero-address and malformed-calldata checks).

## 6. Before mainnet

1. Independent audit by a professional firm. Scope: the contracts of release 2.4.2, exactly the code recorded in [`deployments/release-2.4.2.json`](../deployments/release-2.4.2.json) — the vault with its emergency module, the registry with the fast track, the factory with its proxy, `EPKChains`, and the guard modules. The Watchtower, the SDK and the scripts are not in this scope, so an audit report never covers them.
2. Public testnet deployment (since 2026-11-07) and a bug bounty (not started).
3. The Watchtower as a guardian: at least two, always on, on separate hosts ([watchtower/README.md](../watchtower/README.md)).
3a. The registry owner and the security council as two separate multisigs, and the deployment itself: [`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md).
4. Integration validators for every generic call that will be allowlisted (DEX, lending, bridges).
