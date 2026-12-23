import { type Account, type Address, type Chain, type Hex, type Transport, type WalletClient, encodeFunctionData, zeroAddress } from "viem";
import { requireSameChain } from "./chain.js";
import type { AnyPublicClient } from "./client.js";

import { epkVaultAbi } from "./abi/epkVaultAbi.js";
import { hashOperation } from "./vault.js";

/**
 * The vault's emergency buttons and instant tightening. Each one works at once, without the timelock, and
 * none of them can send funds anywhere except to the owner's own cold wallet.
 *
 * Who may press what (the wallet you pass decides):
 *
 * | Method                                                | Admin | Guardian | Recovery key | Evacuator | Session manager |
 * |---|---|---|---|---|---|
 * | `pause`, `panic`, `revokeAll`, `removeDestination`, `lowerAssetLimit`, `disallowCall`, `revokeAgent`, `bumpNonce` | yes | yes | – | – | – |
 * | `removeSessionManager`, `closeEnvelope`               | yes   | yes      | –            | –         | –               |
 * | `removeSpender`, `removeEvacuator`                    | yes   | yes      | –            | –         | –               |
 * | `revokePolicy`                                        | yes   | yes      | –            | –         | its sessions    |
 * | `evacuate`                                            | yes   | –        | yes          | yes       | –               |
 * | `cancel`                                              | yes   | yes      | yes          | –         | –               |
 * | `recoverAdmin`                                        | –     | –        | yes          | –         | –               |
 *
 * Two exceptions: a guardian or recovery key cannot cancel its own removal, and the admin cannot cancel a recovery.
 * `removeSpender` and the instant `removeEvacuator` need a vault newer than release 2.4.1.
 *
 * Every method simulates the call first, so a wrong key or a wrong state fails with the vault's own error
 * (`explainEpkError`) before any gas is spent, then waits for the receipt.
 */
export class EPKEmergency {
  constructor(
    readonly vault: Address,
    readonly publicClient: AnyPublicClient,
    readonly walletClient: WalletClient<Transport, Chain, Account>,
  ) {}

  private async send(functionName: string, args: readonly unknown[] = []): Promise<Hex> {
    const w = this.walletClient;
    await requireSameChain(this.publicClient, w);
    const call = {
      address: this.vault,
      abi: epkVaultAbi,
      functionName: functionName as never,
      args: args as never,
      account: w.account,
    };
    await this.publicClient.simulateContract(call as never);
    const hash = await w.writeContract({ ...call, chain: w.chain } as never);
    const rc = await this.publicClient.waitForTransactionReceipt({ hash });
    if (rc.status !== "success") throw new Error(`${functionName} reverted (tx ${hash})`);
    return hash;
  }

  // ---------------------------------------------------------------- stop

  /** Stop all payments. Policies, sessions and pending changes stay; unpausing goes through the timelock. */
  pause(): Promise<Hex> {
    return this.send("pause");
  }

  /**
   * The big red button: pause, and end every policy, every session and every pending change for good (only the
   * removal or replacement of a guardian and the recovery key's new admin survive: look for them with `getPendingOperations` and
   * `cancel` each one that is not yours). Afterwards the owner creates the policies again and unpauses, both through the timelock.
   */
  panic(): Promise<Hex> {
    return this.send("panic");
  }

  /** End every policy, session and pending change (with the same exceptions as `panic`) without pausing the vault. */
  revokeAll(): Promise<Hex> {
    return this.send("revokeAll");
  }

  /** Switch off one policy, or close one session; batches already signed for it become invalid. */
  revokePolicy(policyId: bigint): Promise<Hex> {
    return this.send("revokePolicy", [policyId]);
  }

  /** Stop one agent from submitting batches for a policy or session. */
  revokeAgent(policyId: bigint, agent: Address): Promise<Hex> {
    return this.send("revokeAgent", [policyId, agent]);
  }

  /** Forbid one call of a policy (for all sessions of an envelope: `closeEnvelope`). */
  disallowCall(policyId: bigint, target: Address, fnSelector: Hex): Promise<Hex> {
    return this.send("disallowCall", [policyId, target, fnSelector]);
  }

  /** Invalidate batches already signed for a policy: every nonce below `newNonce` is dead. */
  bumpNonce(policyId: bigint, newNonce: bigint): Promise<Hex> {
    return this.send("bumpNonce", [policyId, newNonce]);
  }

  /** The session manager's key was stolen: no new sessions, at once. Those that are open go on: `closeEnvelope` or `revokePolicy`. */
  removeSessionManager(): Promise<Hex> {
    return this.send("setSessionManager", [zeroAddress]);
  }

  /** Close an envelope: all its sessions end for good, at once. Opening it again (`vaultActions.setEnvelope`) goes through the timelock. */
  closeEnvelope(envelopeId: bigint): Promise<Hex> {
    return this.send("setEnvelope", [envelopeId, false, 0, 0n]);
  }

  /** Stop payments to one address. */
  removeDestination(destination: Address): Promise<Hex> {
    return this.send("removeDestination", [destination]);
  }

  /** Stop a contract (a router) from taking tokens within batches. Vaults newer than release 2.4.1. */
  removeSpender(spender: Address): Promise<Hex> {
    return this.send("setSpender", [spender, false]);
  }

  /** Take the evacuator's right away: it is a hot key on a server and may be stolen. At once on vaults newer than release 2.4.1. */
  removeEvacuator(): Promise<Hex> {
    return this.send("setEvacuator", [zeroAddress]);
  }

  /** Lower an asset's limit and / or its co-sign threshold. Neither value may go up. */
  lowerAssetLimit(token: Address, newMaxPerWindow: bigint, newCoSignAbove: bigint): Promise<Hex> {
    return this.send("lowerAssetLimit", [token, newMaxPerWindow, newCoSignAbove]);
  }

  /** Veto a scheduled change (admin, a guardian or the recovery key). */
  cancel(operationId: Hex): Promise<Hex> {
    return this.send("cancel", [operationId]);
  }

  // ---------------------------------------------------------------- evacuate

  /**
   * Send the vault's whole balance of `tokens` (default: every tracked asset) to the owner's cold wallet, and
   * pause it; pending changes end, as with `panic` (when the recovery key evacuates, its own replacement goes on).
   * The address was registered in advance (`vaultActions.setColdWallet`); nobody can choose another.
   * If one token refuses to move, everything reverts: evacuate the others by naming them.
   */
  evacuate(tokens: readonly Address[] = []): Promise<Hex> {
    return this.send("evacuate", [[...tokens]]);
  }

  // ---------------------------------------------------------------- recover the admin

  /**
   * Recovery key: replace a lost or stolen admin key. It takes twice the vault's delay, survives a panic, and
   * the old admin cannot cancel it; a guardian still can. Run `executeRecovery` once the wait is over.
   */
  async recoverAdmin(newAdmin: Address, salt: Hex): Promise<{ hash: Hex; operationId: Hex; data: Hex }> {
    const data = encodeFunctionData({ abi: epkVaultAbi, functionName: "setAdmin", args: [newAdmin] });
    const hash = await this.send("recoverAdmin", [newAdmin, salt]);
    return { hash, operationId: hashOperation(data, salt), data };
  }

  /** Recovery key: finish `recoverAdmin` after the wait (same `newAdmin` and `salt`). */
  executeRecovery(newAdmin: Address, salt: Hex): Promise<Hex> {
    const data = encodeFunctionData({ abi: epkVaultAbi, functionName: "setAdmin", args: [newAdmin] });
    return this.send("executeScheduled", [data, salt]);
  }
}
