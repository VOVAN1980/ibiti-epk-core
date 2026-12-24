# Integrating EPK v2 — developer guide (TypeScript SDK)

For teams that run trading bots, AI agents or payment automation and want their funds in a vault where a
hacked server, a stolen bot key or a misbehaving agent cannot take more than your limits, nor pay addresses you
did not approve. Everything below runs on **BSC Testnet** and **opBNB
Testnet** with `@ibiti/epk-sdk/v2` (`sdk/` in this repository); what needs release 2.4.2 says so (not on the test networks yet). EPK is **not audited and not on mainnet**;
the SDK and the contracts are under the IBITI Labs EPK License: free to read, test on test networks and help
develop; hackathons, grants, real assets and commercial use need written permission (see [`LICENSING.md`](../LICENSING.md)).

**Install** (from this repository; the SDK goes to npm with the finished release; testnet only):

```bash
git clone https://github.com/VOVAN1980/ibiti-epk-core && cd ibiti-epk-core/sdk && npm ci && npm run build
cd /path/to/your-project && npm install /path/to/ibiti-epk-core/sdk viem
```

```ts
import { networks, EPKFactoryClient, VaultAdmin, vaultActions, EPKVaultClient } from "@ibiti/epk-sdk/v2";
```

`npm run check:package` (in `sdk/`) proves this works for an outside team: it installs the package into a
clean empty project from the local build, then
type-checks a TypeScript file against it and reads BSC Testnet through it.

**Fastest start:** `sdk/examples/v2-quickstart.ts` creates your own vault from zero with one funded testnet
key, configures it, lets a bot pay, and shows what a stolen bot key gets back — about 40 seconds
([real run](../deployments/bsc-testnet/release/2026-12-23-sdk-quickstart-2.4.1.log)):

```bash
cd sdk && npm ci
cp .env.example .env          # put a separate, funded testnet key into ADMIN_PRIVATE_KEY
npx tsx examples/v2-quickstart.ts
```

Keep keys out of the command line (shell history). The quickstart throws its guardian and recovery keys away —
fine for a demo, never for a real vault.

## 1. The model in one minute

| Piece | What it is |
|---|---|
| **Vault** | Your own contract (proxy, permanent address). Funds live here, not in a bot wallet. |
| **Admin** | Configures the vault. During setup changes are instant; after `finalizeSetup` every loosening change waits in a **timelock** (≥ 1 hour on mainnets; ≥ 5 minutes on public test networks). |
| **Guardians (≥ 2)** | Independent keys or services (e.g. the EPK Watchtower). They can only **stop** — pause, cancel a scheduled change, tighten — never move funds. |
| **Recovery** | A cold key that can replace a lost admin through the timelock. |
| **Limits** | Per asset, per window, measured on real balance changes. Everything that leaves the vault counts. |
| **Destinations** | The payees: the only addresses that may receive a transfer. |
| **Spenders** | Contracts that may take tokens through an approval, or native value with a call, within a batch (a DEX router); never a plain transfer. |
| **Policy** | A bot / operator key: which calls it may make (`target + function`), value per call, optional **guard**. |
| **Session** | An AI agent's short-lived key with its own budget, opened instantly inside an **envelope** the owner approved. |
| **Guard** | Extra rules per policy / envelope: **DexGuard** (safe swaps against Chainlink prices), **ThreatFeed V2** (blocklist), **CompositeGuard** (both). |

## 2. Create a vault

```ts
import { networks, EPKFactoryClient } from "@ibiti/epk-sdk/v2";

const factory = new EPKFactoryClient(networks.bscTestnet.epk.factory, publicClient, adminWallet);
const { vault } = await factory.createVault({
  guardians: [guardian1, guardian2], // independent: another device, the Watchtower, a partner
  delay: 3600n,                      // timelock for loosening changes after setup
  recovery: coldKey,
  salt: keccak256(toBytes("my-vault-1")),
});
```

`predictVault(...)` returns the address before it exists. The caller is always the admin — nobody can
create a vault "for" you.

## 3. Configure, then go live

```ts
import { VaultAdmin, vaultActions, NATIVE, NATIVE_TRANSFER, selector } from "@ibiti/epk-sdk/v2";

const admin = new VaultAdmin(vault, publicClient, adminWallet);
const { policyIds: [botPolicy] } = await admin.apply([
  vaultActions.setAsset(USDT, parseUnits("1000", 18), 86_400),       // the limit: 1000 USDT, refilled over a day (see below)
  vaultActions.addDestination(TREASURY),                              // the only payee
  vaultActions.setColdWallet(COLD_WALLET),                            // where an evacuation goes; later: 3 x the delay, on a mainnet at least 2 days
  vaultActions.createPolicy(BOT, 0, 0n),                              // the bot's policy (add a guard for trading)
]);
await admin.apply([
  vaultActions.setAgent(botPolicy, BOT),
  vaultActions.setCall(botPolicy, USDT, selector("transfer(address,uint256)")),
]);
await admin.finalizeSetup(); // from now on: loosening changes go through the timelock
```

**What a limit means.** A limit is a bucket that refills steadily, not a counter that resets at midnight. With 1,000
USDT over a day: at most 1,000 can leave at once; after that the vault gets back about 42 an hour. If the bucket is
full when a thief starts, up to **2,000 can leave within the first 24 hours**, and about 1,000 in every further day.
In general, over any period `T` at most `limit + limit × T / window` leaves ([`SPEC_v2.md` §6](SPEC_v2.md)). So choose
half of what you can afford to lose in one window. The same holds for session budgets.

After `finalizeSetup`, the same `admin.apply([...])` **schedules** each change in the timelock and returns
the operations; guardians and the Watchtower see them and can veto. Run them later with
`admin.executeScheduled(result.scheduled)` (the id of a policy created that way is in the `PolicyCreated` event of that transaction). Tightening (pause, remove a destination, lower a limit) stays
instant for the admin and every guardian.

## 4. Let the bot act

```ts
const vaultAsBot = new EPKVaultClient({ address: vault, publicClient, walletClient: botWallet });
const calls = [{ target: USDT, value: 0n, data: encodeFunctionData({ abi: erc20Abi, functionName: "transfer", args: [TREASURY, amount] }) }];
const signed = await vaultAsBot.signBatch({ policyId: botPolicy, agent: BOT, calls, signer: botWallet });
const check = await vaultAsBot.simulate({ policyId: botPolicy, calls, deadline: signed.deadline, signature: signed.signature, agent: BOT });
if (check.ok) await vaultAsBot.execute({ policyId: botPolicy, calls, deadline: signed.deadline, signature: signed.signature });
else console.log(explainEpkError(findRevertData(check.raw))); // e.g. "LimitExceeded(...): … → wait for the window to refill"
```

`availableToSpend(token)` shows what is left in the current window.

**Large payments need the co-signer.** If a batch moves more of an asset than its `coSignAbove` (set with
`setAsset`), the vault also wants the independent co-signer's approval (`setCoSigner`). The co-signer runs on
its own machine with its own key, gets the whole batch, checks it with its own rules and only then signs:

```ts
const message = { policyId: botPolicy, agent: BOT, calls, nonce: signed.nonce, deadline: signed.deadline };
// on the co-signer's machine — refuses unless coSignerWallet is this vault's co-signer, on the vault's chain
const { coSignature } = await vaultOnCoSigner.coSignBatch({ message, signer: coSignerWallet });
await vaultAsBot.execute({ policyId: botPolicy, calls, deadline: signed.deadline, signature: signed.signature, coSignature });
```

`coSignDigest` / `coSignTypedData` give the same approval offline (e.g. for a hardware wallet or a contract co-signer).

## 5. AI-agent sessions

```ts
// during setup, as here; after finalizeSetup each of these waits in the timelock
await admin.apply([
  vaultActions.setSessionManager(BACKEND),                          // your backend opens sessions
  vaultActions.setEnvelope(1n, true, 86_400, 0n),                   // sessions live ≤ 1 day
  vaultActions.setEnvelopeCall(1n, USDT, selector("transfer(address,uint256)")),
  vaultActions.setEnvelopeBudgetCap(1n, USDT, parseUnits("50", 18)), // each session: 50 USDT, refilled over a day
  vaultActions.setEnvelopeGuard(1n, GUARD),                         // needed for anything beyond transfers
]);
// later, instantly, from the backend:
const backend = new EPKVaultClient({ address: vault, publicClient, walletClient: backendWallet });
const hash = await backend.openSession({ envelopeId: 1n, signer: AGENT, agent: AGENT, validUntil: BigInt(now + 3600) });
const sessionId = await backend.sessionId(hash); // use it as policyId
```

The agent signs and submits its own batches exactly like a bot (§4). A session
**without** a guard can only make transfers and approvals the vault inspects itself — swaps and other calls
are refused (`GuardRequired`).

## 6. Trading safely (DexGuard)

```ts
import { deployDexGuard, deployThreatFeed, deployCompositeGuard, planGuardedSwap } from "@ibiti/epk-sdk/v2";

const dex = await deployDexGuard(adminWallet, publicClient, {
  wrappedNative: networks.bscTestnet.dex.wbnb, maxSlippageBps: 100n, maxDeadline: 600n,
  routers: [{ router: networks.bscTestnet.dex.pancakeV2Router, kind: "V2" }],
  tokens: [{ token: WBNB, feed: networks.bscTestnet.chainlink["BNB/USD"], maxAge: 3_600, maxAmountIn: parseEther("1"), minPrice: 10n ** 8n, maxPrice: 10n ** 13n }, /* … */],
});
const router = networks.bscTestnet.dex.pancakeV2Router;
// during setup, as here; after finalizeSetup each of these waits in the timelock
const { policyIds: [trading] } = await admin.apply([
  vaultActions.addSpender(router),                                      // it takes tokens through approvals: never a destination
  vaultActions.setAsset(NATIVE, parseEther("1"), 86_400),               // every traded asset is tracked and limited,
  vaultActions.setAsset(USDT, parseUnits("1000", 18), 86_400),          // native coin too
  vaultActions.createPolicy(BOT, 0, parseEther("0.1"), dex),            // native coin per call: 0.1; the guard checks every swap
]);
await admin.apply([
  vaultActions.setAgent(trading, BOT),
  vaultActions.setCall(trading, router, selector("swapExactETHForTokens(uint256,address[],address,uint256)")),
  // selling tokens also needs swapExactTokensForETH / swapExactTokensForTokens on the router, and approve(address,uint256) on the token
]);
const plan = await planGuardedSwap({ publicClient, guard: dex, router, vault, path: [WBNB, USDT], amountIn, native: true });
// plan.calls → signBatch / execute as in §4. planGuardedSwap throws if the pool is off the Chainlink price.
```

**Never put a router on the list of destinations.** Anything that lies in a router can be taken by anyone, so a key that may
only pay could send tokens there for a thief to collect. `addSpender` lets the router take tokens through an approval, or
native coin with a call, and never a plain transfer. It needs a vault of release 2.4.2 or later: up to 2.4.1 there is one list, a
router has to be a destination, and only the guard keeps transfers away from it. `getVaultHealth` compares the payees with the routers it knows:
those of the presets and of the vault's DexGuards, and the ones you pass.

**A vault that comes from an older release** keeps its lists and its guards; upgrading the code changes neither. Afterwards:

1. Deploy a new DexGuard and CompositeGuard and switch the policies and envelopes to them: guards are immutable.
2. `addSpender` for every router. If you wrap native coin, also for WBNB / WETH, and allow the call `deposit()` on it in the
   policy or envelope (the plain transfer needs a destination, and only the new DexGuard knows `deposit()`).
3. `removeDestination` for all of them.
4. Run `getVaultHealth` again: `router-destination` and `old-guard` must be gone.

What DexGuard blocks and what it does not cover: [`GUARDS_v2.md`](GUARDS_v2.md). Live proof:
[`TESTNET_GUARDS.md`](TESTNET_GUARDS.md).

## 7. Stop, recover, evacuate

```ts
import { EPKEmergency, getVaultHealth, getPendingOperations, formatVaultHealth } from "@ibiti/epk-sdk/v2";

const guardian = new EPKEmergency(vault, publicClient, guardianWallet);
await guardian.pause();                          // no payments; everything else stays
await guardian.panic();                          // pause, and end every policy, session and pending change (but see below)
await guardian.cancel(operationId);              // veto one scheduled change
await guardian.removeSessionManager();           // its key was stolen: no new sessions; closeEnvelope(id) ends those that are open
await guardian.removeEvacuator();                // the evacuator's key was stolen: gone at once (vaults from 2.4.2)

const rescue = new EPKEmergency(vault, publicClient, recoveryWallet);
await rescue.recoverAdmin(newAdmin, salt);       // the admin key is lost or stolen; takes 2 × the delay
await rescue.executeRecovery(newAdmin, salt);

await rescue.evacuate();                         // every tracked asset to the cold wallet registered in advance, and pause

// is this vault set up well? reads only; `fromBlock` = the block the vault was created in
console.log(formatVaultHealth(await getVaultHealth(publicClient, vault, fromBlock)));
await getPendingOperations(publicClient, vault, fromBlock);   // what is waiting in the timelock, decoded
// with `fromBlock` both need a node that serves old events: many free addresses do not, and then they throw instead of guessing
```

**After a panic or an evacuation, look at what is still waiting.** Both end every pending change except two kinds: the removal or
replacement of a guardian, and the recovery key's new admin. If the admin key is stolen, the thief may be waiting for exactly
those. So call `getPendingOperations` and `cancel` each one that is not yours; there is at most one per guardian. One more change goes on when
the **recovery key** evacuates, as above: its own replacement. That key cannot cancel it (`CannotCancel`); a guardian can, and a panic or an
evacuation by the admin or the evacuator ends it. If only the recovery key is
awake, start `recoverAdmin` within one delay and repeat both steps within every delay until it is through.

Register the cold wallet (`vaultActions.setColdWallet`) and, if you want one, an evacuator (`setEvacuator`) during
setup. Who may press which button is in the comment of `EPKEmergency`. After a panic the owner creates the policies
again and unpauses through the timelock. The whole life of a vault, from creation to evacuation, is one runnable
script on a local chain: `cd sdk && npm run example:v2-lifecycle`.

`getVaultHealth` reports what the chain can prove: roles that share a key, a co-signer that also signs payments, limits
too high for the balance, a missing cold wallet, an old or revoked release, pending changes. It cannot see whether a
Watchtower is running or whether two addresses belong to one person.

## 8. Watch, react, upgrade

- `watchVault(publicClient, vault, onEvent)` — scheduled changes arrive decoded and labelled ("allow
  payments to a new address", "UPGRADE the vault's code"), plus batches, outflows, pauses, evacuations, role changes, upgrades.
  Run the [Watchtower](../watchtower/README.md) as a guardian to cancel what you did not plan.
- `explainEpkError(data)` — every error of the vault, the guards, the registry and the factory in one sentence plus what to do (the few that come from OpenZeppelin's base contracts only by name).
- `EPKUpgrader` — opt into a newer release: `schedule`, `status`, `execute`. Test networks: ~5 minutes;
  mainnet: 7-day public release window with the vault's own wait running in parallel; an urgent patch the
  registry's security council flagged: only the vault's own timelock, at least 1 hour ([`FAST_TRACK_v2.md`](FAST_TRACK_v2.md))
  (release 2.4.1 went this way on BSC Testnet and opBNB Testnet: [`TESTNET_RELEASE.md`](TESTNET_RELEASE.md)).

## 9. Checklist before real money

- [ ] One key per role; admin and recovery offline; **at least three** guardians on independent infrastructure (two are only the minimum, [`SECURITY_REVIEW_v2.md`](SECURITY_REVIEW_v2.md) §3.6); a recovery key is set.
- [ ] Limits sized to **half** of what you can afford to lose in the first window (§3); per-session budgets smaller still.
- [ ] `getVaultHealth` reports nothing in `danger` or `warning` that you cannot explain.
- [ ] A cold wallet is registered, and you have tried its key.
- [ ] Every asset the vault holds is tracked, native coin included (`setAsset(NATIVE, …)`): an evacuation leaves the others behind.
- [ ] Only your own addresses as destinations, routers as spenders; every trading policy / envelope has a guard.
- [ ] The Watchtower (or your own monitor) runs as a guardian on a server that is always on, and alerts a human.
- [ ] You rehearsed `pause` / `panic`, recovery and an evacuation (`npm run example:v2-lifecycle`, then on testnet).
- [ ] EPK has been independently audited (not yet) and you hold a commercial license for production use.
