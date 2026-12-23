# @ibiti/epk-sdk

> **Preview — testnet only.** EPK v2 has **not** been independently audited and is not deployed on any mainnet.
> Do not use this SDK or EPK v2 to hold or move real funds. Install, integrate on BSC Testnet, and tell us what
> is missing: info@ibiticoin.com · https://github.com/VOVAN1980/ibiti-epk-core
>
> Not on npm yet (it is published with the finished release): build it from this folder (`npm ci && npm run build`)
> and install it into your project from the path · developer guide:
> [INTEGRATION_v2.md](https://github.com/VOVAN1980/ibiti-epk-core/blob/master/docs/INTEGRATION_v2.md) ·
> licence: IBITI Labs EPK License — free to read, test on test networks and help develop; hackathons, grants, real assets and commercial use need written permission (see `LICENSE`).

TypeScript SDK for **EPK** (IBITI Labs) built on **viem**: EPK vaults (every 2.x release up to 2.4.1), AI-agent sessions,
the timelock, the emergency functions and the guards (DexGuard, ThreatFeed V2, CompositeGuard). In development, like EPK v2 itself.
`@ibiti/epk-sdk` and `@ibiti/epk-sdk/v2` export the same API.

## Start here

**[Developer guide: integrate EPK v2](https://github.com/VOVAN1980/ibiti-epk-core/blob/master/docs/INTEGRATION_v2.md)** — create your own vault, configure it, let a
bot or AI agent act, trade safely, watch and upgrade.

```bash
# from a clone of the repository (examples are not in the npm package):
cd sdk && npm ci && cp .env.example .env   # put a separate, funded testnet key into ADMIN_PRIVATE_KEY
npm run example:v2-quickstart              # your own vault on BSC Testnet from zero, ~40 s, ~0.005 tBNB
npm run example:v2-lifecycle               # a vault's whole life on a local chain (needs Foundry and `forge build`; no keys)
```

New in the SDK for integrators: `EPKFactoryClient` (create / predict your vault), `VaultAdmin` + `vaultActions`
(configure during setup, the timelock afterwards), `deployDexGuard` / `deployThreatFeed` / `deployCompositeGuard`,
`EPKEmergency` (pause, panic, veto, recover a lost admin, evacuate), `getVaultHealth` (is this vault set up well?),
`getPendingOperations`, `networks` (public BSC Testnet and opBNB Testnet addresses with PancakeSwap; on BSC Testnet also Chainlink feeds), `explainEpkError` (every error in one
sentence plus what to do).

## SDK v2 in five calls

```ts
import { createPublicClient, createWalletClient, http } from "viem";
import { bscTestnet } from "viem/chains";
import { EPKVaultClient, planGuardedSwap } from "@ibiti/epk-sdk/v2";

const publicClient = createPublicClient({ chain: bscTestnet, transport: http() });
const vault = new EPKVaultClient({ address: VAULT, publicClient });

// 1. plan a swap at a price the guard will accept (reads Chainlink fair value and the pool quote; throws if the
//    pool is off the market — the trade would be refused on-chain anyway). The guard's list of tokens and its cap per
//    trade are checked in step 3
const plan = await planGuardedSwap({ publicClient, guard: DEX_GUARD, router: ROUTER, vault: VAULT,
  path: [WBNB, USDT], amountIn: 10n ** 15n, native: true });
// 2. sign the batch with the bot's / agent's key (EIP-712, identical to the vault's digest)
const signed = await vault.signBatch({ policyId, agent: botAddress, calls: plan.calls, signer: botWallet });
// 3. dry-run: { ok: true } or the decoded reason, e.g. PriceTooLow, BudgetExceeded, GuardRequired
const sim = await vault.simulate({ policyId, calls: plan.calls, deadline: signed.deadline, signature: signed.signature, agent: botAddress });
// 4. submit (the bot's wallet is the agent the batch was signed for)
if (sim.ok) await new EPKVaultClient({ address: VAULT, publicClient, walletClient: botWallet })
  .execute({ policyId, calls: plan.calls, deadline: signed.deadline, signature: signed.signature });
```

### Opt-in upgrades and live events

```ts
import { EPKUpgrader, watchVault } from "@ibiti/epk-sdk/v2";

const upgrader = new EPKUpgrader(VAULT, publicClient, adminWallet);
const stop = watchVault(publicClient, VAULT, (e) => console.log(e)); // scheduled changes arrive decoded and labelled
const { operationId } = await upgrader.schedule(NEW_RELEASE, salt);   // may run during the release window
const s = await upgrader.status(NEW_RELEASE, salt, fromBlock);        // "waiting" | "ready" | …, executableAt
if (s.state === "ready") await upgrader.execute(NEW_RELEASE, salt);   // same address, same funds
```

On public test networks the whole cycle takes about 5 minutes (same code as mainnet, minute-scale
delays); on mainnet the release window is 7 days and the vault's own wait runs in parallel.

Also: `availableToSpend` / `budgetAvailable` (limits left), `openSession` (AI-agent sessions),
`schedule` / `executeScheduled` / `cancel` + `hashOperation` (timelock), `envelopeGuard`, `DexGuardClient`
(`minimumOut`, `maximumIn`, `price`), `isCallBlocked` (ThreatFeed V2), batch builders `v2SwapExactTokens`,
`v2SwapExactNative`, `v2SwapExactTokensForNative`, and `decodeEpkError` for every vault and guard error.

```bash
npm run test:v2      # digests and operation ids equal the live vault's, every on-chain rejection decodes; with Foundry also a vault's whole life
npm run example:v2   # read-only walkthrough against the guard demo vault (EPKVault 2.4.1) on BSC Testnet (signs and simulates, sends nothing)
npm run example:v2-upgrade   # opt-in upgrade on BSC Testnet driven by the SDK (needs the demo admin key; sends transactions)
```

## Which SDK for which vault

| Vault release | What this SDK can do with it |
|---|---|
| newer than 2.4.1 | everything |
| 2.4.0, 2.4.1 | everything except spenders (`addSpender`, `removeSpender`) and the instant removal of the evacuator |
| 2.3.x | as 2.4.0; an urgent fix waits like a normal release |
| 2.1.x, 2.2.x | as 2.3.x, without the evacuation (it came with 2.3.0) |
| 2.0.x | as 2.1.x, and sessions have no guards |

An SDK never changes a vault: the owner upgrades it on-chain, and the SDK reads its version.

How the guards work and what they do not cover: [`docs/GUARDS_v2.md`](https://github.com/VOVAN1980/ibiti-epk-core/blob/master/docs/GUARDS_v2.md).

## License

The bundled guard bytecode targets the Shanghai EVM (PUSH0): BSC, Ethereum and their test networks.

The SDK and the guard creation bytecode it bundles are part of EPK, under the IBITI Labs EPK License — see `LICENSE`
and [LICENSING.md](https://github.com/VOVAN1980/ibiti-epk-core/blob/master/LICENSING.md).
