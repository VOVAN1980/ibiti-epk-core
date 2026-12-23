# Mainnet deployment

**Not done yet.** EPK goes to a mainnet only after the independent audit of the exact code recorded in
[`deployments/release-2.4.1.json`](../deployments/release-2.4.1.json). This page is the plan for that day; the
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
- the people who sit in both cannot reach both thresholds on their own;
- neither Safe has a module: a module acts without the owners' signatures. (Owners that are Safes themselves are not looked
  into: use people's own addresses.)

People change inside the multisigs (a Safe swaps its own signers), so neither address ever has to.

## Before

1. The audit is finished, its findings are fixed, and the auditor has checked the fixes.
2. `python scripts/v2/release_manifest.py` on a clean checkout of the audited commit: every contract is `OK`.
3. `python scripts/v2/check_storage_layout.py`, the whole test suite and the scanners pass on that commit.
4. Both Safes exist on the target network. Every signer has signed one harmless test transaction from their own device.
5. Two Watchtowers are ready on two hosts.
6. The bug bounty and the contact for security reports are public.

## Rehearse

On a fork of the live network, with the real addresses of both Safes. Sends nothing, records nothing:

```bash
EPK_OWNER=0x… EPK_COUNCIL=0x… \
  forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --rpc-url $MAINNET_RPC
```

## Deploy

With a hardware wallet that holds only gas. The deployer gets no rights in anything it deploys. The script asks for
the exact confirmation phrase in `EPK_MAINNET_CONFIRM` (constant `CONFIRMATION`), and never for a private key.

```bash
forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --rpc-url $MAINNET_RPC --ledger --broadcast --slow --verify
```

It deploys the vault implementation (its constructor deploys the emergency module), the registry with that
implementation as its first release, and the public factory; then it checks versions, roles and the 7-day release
window. When every transaction is mined, write the record. It reads the contracts from the chain, compares the code of all four with this build, and sends nothing:

```bash
forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --sig "record(address,address,address)" <implementation> <registry> <factory> --rpc-url $MAINNET_RPC
```

## After

1. Verify the source on the explorer. `record` has already compared the deployed code with this build; the explorer also
   covers what the constructors did.
2. Create IBITI Labs' own vault first, with small funds, and run it for a while: payments, a session, a cancelled
   change, `panic`, recovery, an evacuation.
3. Add the addresses to the SDK (`sdk/src/v2/networks.ts`) and publish the package.
4. Only then customers, with low limits at the start.

## Who holds the keys

Open: the people for the two Safes are not chosen yet.
