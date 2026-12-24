import type { Hex } from "viem";

import { decodeEpkError } from "./vault.js";

/** What each EPK error means and what to do about it — for logs, dashboards and support. */
export const epkErrorHelp: Record<string, { meaning: string; fix: string; /** following the advice would loosen a rule */ loosens?: true }> = {
  // ---- batches: who may act, and when
  AgentNotAllowed: { meaning: "The sender is not an allowed agent of this policy or session.", fix: "Submit from the agent address the policy / session was opened for." },
  AgentExpired: { meaning: "The agent's permission on this policy has expired.", fix: "Renew it with setAgent (timelocked)." },
  BadSignature: { meaning: "The batch was not signed by the policy's / session's key (or for another agent, nonce, deadline, vault or chain).", fix: "Sign with signBatch for this vault, policy, agent and the current nonce." },
  PolicyInactive: { meaning: "The policy or session is switched off, or was cut off by panic / an envelope switch-off.", fix: "Open a new session, or have the owner re-activate the policy through the timelock." },
  PolicyNotFound: { meaning: "No policy or session with this id.", fix: "Check the id (sessions start at 2^128)." },
  Expired: { meaning: "The batch deadline or the policy expiry has passed.", fix: "Sign again with a later deadline." },
  DeadlineRequired: { meaning: "The batch has no deadline.", fix: "Pass a deadline (signBatch sets one hour by default)." },
  IsPaused: { meaning: "The vault is paused (a guardian or the admin pressed pause / panic).", fix: "Nothing can run until the owner unpauses through the timelock." },
  SetupNotFinished: { meaning: "The vault is still in setup; nothing leaves it before finalizeSetup, neither a batch nor an evacuation.", fix: "Admin: VaultAdmin.finalizeSetup()." },
  BadCalldata: { meaning: "Empty batch or more than 16 calls.", fix: "Send 1–16 calls per batch." },
  NonceTooLow: { meaning: "The nonce was already used or bumped.", fix: "Read the current nonce and sign again." },
  // ---- what a call may do
  CallNotAllowed: { meaning: "This target + function is not allowed for the policy / session envelope.", fix: "Owner: allow it with setCall / setEnvelopeCall (timelocked)." },
  DestinationNotAllowed: { meaning: "Funds or an approval would go to an address that is not on the vault's lists. A spender (a router) takes approvals and calls, but never a plain transfer.", fix: "Owner: addDestination for a payee, addSpender for a router (both timelocked) — or this is an attack being stopped." },
  ValueTooHigh: { meaning: "Native value above the policy's / envelope's per-call cap.", fix: "Send less per call or raise the cap through the timelock." },
  UntrackedAsset: { meaning: "The token is not tracked (no limit configured), so the vault refuses to move it.", fix: "Owner: setAsset with a limit (timelocked)." },
  ForbiddenApproval: { meaning: "setApprovalForAll(true) is never allowed.", fix: "Approve single amounts inside a batch and reset them to 0." },
  AllowanceLeft: { meaning: "An approval made in the batch was not reset to 0 by its end.", fix: "End the batch with approve(spender, 0)." },
  TokenCallFailed: { meaning: "A token transfer / approve returned false.", fix: "Check balances and the token's rules." },
  BadTarget: { meaning: "The call targets the zero address or the vault itself.", fix: "Target the token, router or recipient instead." },
  GuardRequired: { meaning: "An agent session without a guard tried a call the vault cannot inspect itself (e.g. a swap).", fix: "Owner: give the envelope a guard (setEnvelopeGuard, timelocked) — or it is an agent going around the protection." },
  NoColdWallet: { meaning: "Evacuation is off: the vault has no cold wallet registered.", fix: "Register the owner's cold wallet with setColdWallet (timelocked after setup)." },
  NotEvacuator: { meaning: "Only the admin, the recovery key or the evacuator may evacuate.", fix: "Use one of those keys; guardians can panic but never move funds." },
  // ---- limits
  LimitExceeded: { meaning: "The vault-wide limit for this asset in the current window would be exceeded.", fix: "Wait for the window to refill (availableToSpend) or raise the limit through the timelock." },
  BudgetExceeded: { meaning: "This session's own budget for the asset would be exceeded.", fix: "Wait for it to refill (budgetAvailable) or use another session." },
  CoSignatureRequired: { meaning: "This outflow is above the co-sign threshold and needs the co-signer's signature.", fix: "Have the co-signer approve the batch (coSignBatch) and pass it as coSignature." },
  OutsideEnvelope: { meaning: "The session asked for more than its envelope allows (expiry or inactive envelope).", fix: "Open the session inside the envelope's max TTL, on an active envelope." },
  // ---- configuration and timelock
  NotTimelocked: { meaning: "Either this change loosens the rules and must go through the timelock, or it is a tightening (e.g. removing a spender or the evacuator) tried with a key that is neither the admin nor a guardian.", fix: "A tightening: use the admin or a guardian key, it works at once. A loosening: schedule it (VaultAdmin.apply after setup) and execute after the delay. On vaults up to release 2.4.1 the removal of the evacuator always goes through the timelock. A pause does not stop that key: it can still evacuate, but only to your cold wallet, and every evacuation ends the waiting removal.", loosens: true },
  NotAdmin: { meaning: "Only the vault admin may do this.", fix: "Use the admin key." },
  NotAdminOrGuardian: { meaning: "Only the admin or a guardian may do this.", fix: "Use the admin or a guardian key." },
  NotAdminOrRecovery: { meaning: "Only the admin (or the recovery key for its own operations) may execute this.", fix: "Execute with the admin key." },
  NotRecovery: { meaning: "Only the recovery key may do this.", fix: "Use the recovery key." },
  NotSessionManager: { meaning: "Only the session manager may open / close sessions.", fix: "Use the session manager key." },
  OperationNotReady: { meaning: "The scheduled change's delay has not passed yet.", fix: "Wait until readyAt (see the OperationScheduled event)." },
  UnknownOperation: { meaning: "No such scheduled operation (never scheduled, executed, or cancelled by a guardian).", fix: "Schedule it again; if a guardian cancelled it, find out why." },
  StaleOperation: { meaning: "The scheduled change expired (grace period passed) or was invalidated by panic / an upgrade.", fix: "Schedule it again." },
  OperationExists: { meaning: "The same operation (data + salt) is already scheduled, or (from 2.4.1) another removal or replacement of this guardian, or another new admin by the recovery key, is still pending.", fix: "Cancel the pending one first, or wait for it." },
  CannotCancel: { meaning: "This operation cannot be cancelled by this caller.", fix: "Use a key that may cancel it." },
  BadDelay: { meaning: "Delay out of range (1 hour – 30 days; from 5 minutes on test networks with vault 2.3).", fix: "Pick a delay in range." },
  BadRole: { meaning: "This address may not take that role: it is the vault itself, or it already holds another role (from 2.4.1 also the cold wallet and the evacuator).", fix: "Use a separate key for each role." },
  TooFewGuardians: { meaning: "At least 2 guardians are needed before the vault can go live.", fix: "Add guardians, then finalizeSetup." },
  TooManyAssets: { meaning: "At most 16 tracked assets.", fix: "Untrack an asset first." },
  NotTighter: { meaning: "This instant change does not tighten the rules.", fix: "Loosening changes go through the timelock." },
  IsSession: { meaning: "Per-policy settings never apply to sessions.", fix: "Change the session's envelope instead." },
  SetupAlreadyFinished: { meaning: "The setup phase is over.", fix: "Use the timelock for further changes." },
  ZeroAddress: { meaning: "A required address is zero.", fix: "Pass a real address." },
  BadOperation: { meaning: "This operation is not allowed (e.g. a release without migration).", fix: "Use the dedicated function (e.g. scheduleUpgrade)." },
  ImplementationNotApproved: { meaning: "The new code is not (yet) an approved release of the vault's registry, or was revoked.", fix: "Wait for the release window to end; if revoked, do not upgrade." },
  NotNewerVersion: { meaning: "The release is not newer than the vault's current version.", fix: "Pick a newer release." },
  Reentrancy: { meaning: "A call tried to re-enter the vault.", fix: "Remove the re-entering call." },
  FailedCall: { meaning: "A call in the batch failed without a reason (e.g. the vault does not hold enough of the asset, or the target reverted silently).", fix: "Check the vault's balance and the target call. If it was a scheduled change of the vault itself, its release may not know that function yet: upgrade the vault first." },
  // ---- release registry and factory (IBITI Labs' side: listing and fast-tracking releases)
  NotOwner: { meaning: "Only the owner of this registry or feed may do this.", fix: "Use the owner's multisig." },
  NotPendingOwner: { meaning: "Only the address the ownership was offered to may accept it.", fix: "Accept with the new owner." },
  NotCouncil: { meaning: "Only the registry's security council may fast-track a release.", fix: "Use the council's multisig; a registry without a council has no fast track." },
  NotOwnerOrCouncil: { meaning: "Only the registry owner or the security council may revoke a release.", fix: "Use one of the two multisigs." },
  CouncilIsOwner: { meaning: "The security council and the registry owner must be different addresses (registry 2.4.1).", fix: "Use a second, independent multisig." },
  BaseNotReviewed: { meaning: "The release this patch builds on has not been through its own public window, so the patch may not skip it either.", fix: "Name a base that has, or let the patch wait for its own window." },
  PreviousNotApproved: { meaning: "The release listed before this patch is itself still in its public window or revoked, so the patch may not skip the window (registries of 2.4.1).", fix: "Wait for that release's window, or let the patch wait for its own." },
  NotAPatch: { meaning: "Only a patch (same major and minor version as its base, and higher) can be fast-tracked.", fix: "Let the release pass its full public window." },
  NotPending: { meaning: "Nothing to fast-track: the release is already usable, or it was revoked.", fix: "Check the release with EPKRegistryClient.release()." },
  UnknownRelease: { meaning: "This implementation is not listed in the registry.", fix: "Propose it first." },
  AlreadyListed: { meaning: "This implementation is already listed.", fix: "Nothing to do." },
  VersionTooOld: { meaning: "The version is not higher than the registry's first release.", fix: "Raise vaultVersion() in the release." },
  VersionTaken: { meaning: "This number belongs to a release that was usable or still may be. It stays taken, also after that release is revoked: a vault may be running it.", fix: "Use the next number. (Only a release revoked inside its public window gives its number back.)" },
  VersionNotHigher: { meaning: "The version is not higher than the last one listed (registries up to 2.4.1).", fix: "Raise vaultVersion() in the release." },
  VersionStepTooLarge: { meaning: "The version jumps by more than one major version.", fix: "Use the next version number." },
  NoCode: { meaning: "There is no contract at this address.", fix: "Deploy the implementation first." },
  DelegatedCode: { meaning: "This address is an EIP-7702 account: its code can change at any time.", fix: "List a real contract." },
  NotAVault: { meaning: "This contract is not an EPKVault implementation (no vaultVersion()).", fix: "List the EPKVault implementation." },
  // ---- DexGuard
  RecipientNotVault: { meaning: "The swap would send its output somewhere other than the vault.", fix: "Set the recipient / to to the vault — or this is an attack being stopped." },
  PriceTooLow: { meaning: "The swap accepts less than the Chainlink fair value minus the allowed slippage (bad pool or manipulated price).", fix: "Use DexGuardClient.minimumOut / planGuardedSwap; skip pools that are off the market." },
  PriceTooHigh: { meaning: "An exact-output swap would pay more than the fair value plus slippage.", fix: "Use DexGuardClient.maximumIn." },
  TokenNotAllowed: { meaning: "A token in the path is not on the guard's list.", fix: "Trade only listed tokens, or deploy a guard that lists it.", loosens: true },
  UnsupportedCall: { meaning: "A call the guard does not support: unknown router function, multicall, fee-on-transfer variants, other contracts.", fix: "Use a supported swap function on a configured router." },
  ApproveToNonRouter: { meaning: "An approval to an address that is not a configured router.", fix: "Approve only the router, and reset to 0 after the swap." },
  BadDeadline: { meaning: "The swap's own deadline is in the past or too far ahead.", fix: "Use a deadline within the guard's maxDeadline from now." },
  AmountTooLarge: { meaning: "The trade is larger than the guard's per-trade cap for this token.", fix: "Split it, or use a guard with a higher cap.", loosens: true },
  StalePrice: { meaning: "The Chainlink price is stale or inconsistent.", fix: "Wait for a fresh price; no reliable price, no swap." },
  BadPrice: { meaning: "The Chainlink price is zero, negative or outside the guard's sanity bounds.", fix: "Do not trade until the feed is healthy." },
  BalanceCheckFailed: { meaning: "After the batch, the vault received less than the swaps guaranteed (malicious router, transfer tax).", fix: "Avoid this router / token." },
  BadPath: { meaning: "The swap path is malformed, too long, not encoded the standard way, or does not match native in/out.", fix: "Check the path." },
  BuysBackWhatItSold: { meaning: "The batch buys back an asset it has sold. There and back in one batch would hide the loss from the daily limit.", fix: "Swap one way per batch; sell and buy back in separate batches." },
  BadAmount: { meaning: "Zero amount or zero minimum.", fix: "Set amounts and minimums." },
  NativeNotAllowed: { meaning: "Native value on a swap that cannot take it (token-in or V3 swaps).", fix: "Send value 0, or use a native-in V2 function." },
  BadConfig: { meaning: "The guard configuration is invalid.", fix: "See the DexGuard constructor rules." },
  PriceLimitNotAllowed: { meaning: "A V3 single-pool swap with a price limit: the router could fill only part of it while charging the full maximum.", fix: "Set sqrtPriceLimitX96 to 0." },
  RecipientNotAllowed: { meaning: "Tokens sent directly to a router or to the wrapped native token (anyone can sweep a router's balance; tokens sent to WBNB/WETH are lost).", fix: "Swap through the router with an approval; never transfer to it." },
  // ---- ThreatFeed V2 / CompositeGuard
  BlockedAddress: { meaning: "An address in the call is on the ThreatFeed blocklist (drainer, exploited token, compromised payee).", fix: "Do not interact with it; unblocking takes a delay and can be vetoed." },
  NotAnAddress: { meaning: "A number this small is no real address; blocking it would stop honest calls that carry it as an amount.", fix: "Block the full address." },
  Lapsed: { meaning: "The unblock was scheduled more than 14 days ago and nobody finished it.", fix: "Schedule it again if it is still wanted." },
  AddressEmptyCode: { meaning: "A contract that had to be called has no code: a legacy rule of the CompositeGuard is gone, or a wrong address was given.", fix: "Deploy a new CompositeGuard without it and switch to it; for a release, check the address.", loosens: true },
  BadChildren: { meaning: "A CompositeGuard needs 1 to 8 different rules, each of them a contract, and one flag for each.", fix: "Check the list given to its constructor." },
  NotBlocked: { meaning: "This address is not on the blocklist.", fix: "Nothing to do." },
  NotScheduled: { meaning: "Nobody has scheduled the unblocking of this address (or it was vetoed or already done).", fix: "The feed's owner: scheduleUnblock first." },
  NotReady: { meaning: "The delay before an unblocking has not passed yet.", fix: "Wait until it is ready; until then a blocker can still veto it." },
  NotOwnerOrBlocker: { meaning: "Only the feed's owner or one of its blockers may do this.", fix: "Use one of those keys." },
  TooMany: { meaning: "More than 256 addresses at once.", fix: "Split the list." },
  NotVault: { meaning: "Only the vault itself may call this composite on its own behalf.", fix: "Use the composite as the vault's guard, not directly." },
};

/** One line a human can act on, for any revert data from an EPK contract (`findRevertData` of an error; undefined = there is none). */
export function explainEpkError(data: Hex | undefined): string {
  if (data === undefined || data === "0x") return "no revert data: the node failed, or the call reverted without a reason. Look at the error itself";
  const e = decodeEpkError(data);
  if (!e) return `unknown revert (${data.slice(0, 10)})`;
  const name = e.errorName as string;
  if (name === "Error") return `revert: ${String((e.args as readonly unknown[] | undefined)?.[0] ?? "")}`;
  const help = epkErrorHelp[name];
  const args = e.args && (e.args as readonly unknown[]).length ? `(${(e.args as readonly unknown[]).join(", ")})` : "";
  const loosening = help?.loosens || /timelock|addDestination|raise/i.test(help?.fix ?? "");
  const caution = loosening
    ? " (A called token or router can return the same error data: confirm on the vault before loosening anything.)"
    : "";
  return help ? `${name}${args}: ${help.meaning} → ${help.fix}${caution}` : `${name}${args}`;
}
