# Mainnet deployment

**Not done yet.** EPK goes to a mainnet only after the independent audit of the exact code recorded in
[`deployments/release-2.4.2.json`](../deployments/release-2.4.2.json). This page is the plan for that day; the
script has only been run on local chains and forks.

## Decided once, for good

| What | Why it cannot be corrected later |
|---|---|
| The registry's **security council** | `council` is immutable. If its keys are lost, that registry has no fast track any more; the normal 7-day path still works |
| Each vault's **registry** | A vault keeps the registry it was created with. A new registry serves only new vaults |

So the registry owner and the council must be right on the first day. The script refuses to deploy unless:

- both are multisigs (Safe) and they are different contracts. From 2.4.1 the registry itself refuses an owner that
  is also the council, at creation and in every later transfer;
- each needs **at least two signatures** and has at least one signer more than it needs, so one stolen key does
  nothing and one lost key stops nothing (for example 2 of 3);
- the people who sit in both cannot reach **either** threshold on their own: enough people for one role never include enough for the other;
- neither has a module (a module acts without the owners' signatures) or a transaction guard (a guard can block every
  transaction for good, also the one that would remove it), and neither is an ordinary account that borrows a Safe's code
  (EIP-7702: its own key still acts alone);
- neither has the registry as its fallback handler: whoever calls a Safe with a function it does not know reaches that handler in
  the Safe's name, without a signature.

**What the script cannot prove**, so a person checks it before (see "Before"): that each address is a genuine Safe. Any contract
can give the right answers, and whoever creates a Safe can hide a module in it that no list shows. Owners that are Safes
themselves are not looked into either: use people's own addresses. And what the owners of a Safe change after `record` (a module, a
guard, the fallback handler) nobody checks again.

People change inside the multisigs (a Safe swaps its own signers), so neither address ever has to.

## Before

1. The audit is finished, its findings are fixed, and the auditor has checked the fixes.
2. `forge build`, then `python scripts/v2/release_manifest.py` on a clean checkout of the audited commit: every contract is `OK`.
3. `python scripts/v2/check_storage_layout.py`, the whole test suite and the scanners pass on that commit.
4. Both Safes exist on the target network. IBITI Labs has created them itself in the official Safe app, never taken over from
   somebody else. For each, the creation transaction on the explorer goes to the official Safe factory, and its setup names only
   the owners, the threshold and the official fallback handler: no other contract is called (`to` is zero or an official Safe
   contract). Every signer has signed one harmless test transaction from their own device.
5. Two Watchtowers are ready on two hosts.
6. The bug bounty and the contact for security reports are public.

## Rehearse

On a fork of the live network, with the real addresses of both Safes. Every signer compares the two addresses once; then they
stay set, unchanged, for all three commands of this page. Sends nothing, records nothing:

```bash
export EPK_OWNER=0x… EPK_COUNCIL=0x…
forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --rpc-url $MAINNET_RPC
```

## Deploy

With a hardware wallet that holds only gas. The deployer gets no rights in anything it deploys. The script asks for
the exact confirmation phrase in `EPK_MAINNET_CONFIRM` (constant `CONFIRMATION`), and never for a private key.

```bash
EPK_MAINNET_CONFIRM="<the phrase>" \
  forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --rpc-url $MAINNET_RPC --ledger --sender <deployer> --broadcast --slow --verify
```

It deploys the vault implementation (its constructor deploys the emergency module), the registry with that
implementation as its first release, and the public factory. Versions, roles and the 7-day release window are checked before
anything is sent, on what the run would create. When every transaction is mined, write the record. The deployer's address and its nonce before the first contract (the
script prints both) give the addresses of all three, so no other contract can be written down by mistake. The code of all four
contracts is compared with this build; nothing is sent:

```bash
forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --sig "record(address,uint256)" <deployer> <nonce> --rpc-url $MAINNET_RPC
```

If the broadcast stops half way, nothing has been recorded and nothing depends on what was sent: start again. The set that counts
is the one that is recorded. **Never use `--resume`**: Foundry then sends the transactions it has stored, also those of a rehearsal, without
running the script, so without the phrase and without any check. Delete `broadcast/DeployMainnet.s.sol` after every rehearsal.

## After

1. Verify the source on the explorer. `record` has already compared the deployed code with this build; the explorer also
   covers what the constructors did.
2. Create IBITI Labs' own vault first, with small funds, and run it for a while: payments, a session, a cancelled
   change, `panic`, recovery, an evacuation.
3. Add the addresses to the SDK (`sdk/src/v2/networks.ts`) and publish the package.
4. Only then customers, with low limits at the start.

## Who holds the keys

Open: the people for the two Safes are not chosen yet.
