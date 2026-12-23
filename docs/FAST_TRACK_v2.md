# Fast track for urgent security fixes (roadmap 6b)

Status: **built, tested and used on BSC Testnet and opBNB Testnet: on 2026-12-23 release 2.4.1, a security patch, went through the whole urgent cycle on both networks — the registry owner alone was refused, the security council flagged it, and a vault took it through its own timelock ([`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)); not audited, not on any mainnet.**

## The problem

A new EPKVault release becomes usable only after a public window, so that anyone can inspect it first:

- **7 days** on mainnets;
- **5 minutes** on the public test networks (BSC Testnet, opBNB Testnet, Sepolia).

Each vault then opts in through its own upgrade wait, which runs at the same time as the window:

- at least **2 days** on mainnets (`max(2 × the vault's timelock, 2 days)`);
- **5 minutes** on the test networks.

So a release normally reaches a vault after **about 7 days** on mainnet, and after **about 5 minutes** on a test network.

For an urgent security fix, 7 days on mainnet is far too long. Funds are not exposed in the meantime: the owner or a guardian can pause the vault at once (`panic`), and the owner or recovery key can evacuate every tracked asset to the cold wallet registered in advance. But the vault cannot do its normal work until the fix arrives.

## The rule

The release registry gets one more role: a **security council**, a multisig. Its address is fixed when the registry is created. With no council, there is no fast track.

| Who | What they can do | What they cannot do |
|---|---|---|
| Registry owner (IBITI) | propose a release; revoke a release | skip the public window |
| Security council | flag an already-proposed **patch** release as urgent, which makes it usable at once (`fastTrack`); revoke a release instantly | list code; touch any vault |
| Vault owner (admin) | decide whether to upgrade their own vault (`scheduleUpgrade`) | upgrade without their vault's own timelock |
| Guardians, recovery key | veto the pending upgrade (`cancel`); `panic` cancels it too | — |

The council names the release the patch builds on, its **base**. A **patch** has the same major and minor version as its base and a higher number: 2.4.5 on base 2.4.4 is a patch, 2.5.0 is not and always keeps its full window.

- **The base has been reviewed itself.** It must have been through its own public window (or been fast-tracked). Otherwise a new minor release still in its window (2.5.0) could reach vaults at once inside "its" patch (2.5.1). A release revoked inside its window never counts as reviewed.
- **The base may have been revoked since**, for example because of the very flaw the patch fixes. So the order of revoking and fixing does not matter.
- **Another release is never in the way.** Releases are listed by number, not in order of arrival: while 2.5.0 waits in its public week, an urgent 2.4.x can be listed and flagged. A release revoked inside its public window gives its number back, so junk listed with a stolen key uses up no numbers. A release that was usable keeps its number for good, also after it is revoked: a vault may be running it, and could never move to other code with the same number. `latestRelease` is simply the highest number listed and may name revoked junk; `allReleases` lists everything, and the SDK looks there for the newest usable one.
- **The council is never the registry owner**, neither at creation nor after a transfer of ownership (`CouncilIsOwner`). One address in both roles could list code and flag it urgent alone.

**When a patch turns out to be bad**, revoke **every** release that contains the bad code, one by one: revocation is per release. Then list the correction under the next number and flag it, on the bad patch or on the release before it.

**Before a fix is flagged**, revoke every waiting release with a higher number that lacks the fix. A vault only ever moves to a higher number, so after the urgent 2.4.x it could otherwise move on to a 2.5.0 that was built before the flaw was known. The registry cannot see this; it is a step of every urgent release.

These rules live in the registry, and a vault keeps the registry it was created with. Registries deployed on the test networks with releases 2.4.0 and 2.4.1 have older rules: there the base is always the release listed just before. Those of 2.4.0 do not check whether that release is usable (the gap R6-1 stays open there). Those of 2.4.1 require it to be usable, so there a waiting or revoked release closes the urgent path.

A vault asks the registry whether a release is flagged urgent (`isUrgent`). For an urgent fix it waits only its **own timelock**, the one it uses for every other change, if that is shorter than the normal upgrade wait:

- at least **1 hour** on mainnets (the shortest timelock a vault may have);
- **5 minutes** on the test networks.

An owner who set a longer timelock keeps it, also for urgent fixes. A registry that predates the fast track has no `isUrgent`, and its vaults simply keep the normal path.

## Resulting times

| | Mainnet | Public test networks |
|---|---|---|
| Normal release | about 7 days (window 7 days, vault wait ≥ 2 days, running together) | about 5 minutes (5 + 5 minutes, running together) |
| Urgent patch flagged by the council | **the vault's own timelock, at least 1 hour** | about 5 minutes |

On test networks the fast track changes almost nothing in time, because everything already takes minutes there. Its value is on mainnet.

## Who holds the council keys

**Not decided yet.** The contracts require only that it is not the registry owner: the council is one address, and the multisig behind it decides how many signatures it needs and who holds the keys. It has to be settled before a registry with a council is deployed.

Two rules apply to whatever is chosen:

- The key that proposes releases (registry owner) and the council keys are held by different people, or at least on different devices, so no single stolen key or device can both propose code and flag it urgent. The contract can compare addresses, not people; the mainnet script also compares the signers of both multisigs ([`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md)).
- The council's address cannot be changed later. A multisig that survives one lost key (for example 2 of 3) keeps the fast track usable; with 2 of 2, one lost key ends it for that registry (the normal path still works).

## Threat model

- **The registry owner's (IBITI's) key is stolen.**
  - The attacker can propose a release but cannot skip the window. The council revokes it at once.
  - Junk releases do not close the urgent path, and they use up no version numbers if they are revoked inside their 7 days.
  - The attacker can also revoke good releases, which blocks new vaults and upgrades but touches no vault that exists. Only the owner key itself can end this, so it is a multisig on a mainnet.
  - Vault owners have 7 days to notice on mainnet, and they would also have to opt in themselves.
- **The registry owner's key and two council keys are stolen.**
  - The attacker's "patch" becomes usable at once. Every vault owner must still opt in, and then wait their vault's own timelock — at least 1 hour on mainnet.
  - Guardians can veto during that wait, and the Watchtower cancels any change the owner did not pre-approve.
- **The council alone is compromised.**
  - It cannot list code. It can only make a proposed patch usable earlier, or revoke releases.
  - Revoking releases can block upgrades (denial of service), but it cannot move funds.
- **A vault owner's (admin's) key is stolen.**
  - The thief can schedule an upgrade only to a release in the registry; the 1-hour path applies only to a patch the council flagged. The guardians and the Watchtower can veto as for any other change.
- **The council's keys are lost.** The fast track is unusable, and releases take the normal path.

## Not covered

- **Vaults keep the registry they were created with.** Registries deployed before this change have no council, so their vaults keep the normal path. On BSC Testnet and opBNB Testnet the vaults created before 2026-11-18 stay on those registries; new vaults from the SDK's public factories get a registry with a council.
- **Vaults below 2.4.0** still wait their normal 2 days on mainnet for a flagged fix: the shorter wait is part of the vault code.

## Tests

`test/v2/EPKRegistry.fastTrack.t.sol` covers:

- only the council can fast-track;
- the owner alone cannot;
- the council cannot list code;
- unlisted, revoked or already active releases are refused;
- minor releases are refused;
- with no council, nobody can fast-track;
- the council can revoke;
- an urgent fix installs after the vault's own 1-hour timelock on mainnet rules, not earlier;
- a vault with a longer timelock keeps it;
- the same patch without the flag still waits the normal 2 days;
- a vault on a registry without `isUrgent` still upgrades the normal way;
- a guardian can still veto;
- only the vault owner can start the upgrade;
- on a test network the cycle stays about 5 minutes.
