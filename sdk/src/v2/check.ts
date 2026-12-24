import { type Address, type Hex, getAddress, maxUint128, zeroAddress } from "viem";
import { GRACE_PERIOD, inBatches, patiently, readOperation, readOrAbsent } from "./chain.js";
import type { AnyPublicClient } from "./client.js";

import { epkRegistryAbi } from "./abi/epkRegistryAbi.js";
import { epkVaultAbi } from "./abi/epkVaultAbi.js";
import { networks } from "./networks.js";
import { describeScheduledCall, scheduledCallLabels } from "./watch.js";

/** `danger`: act now. `warning`: fix it before the vault holds real money. `info`: worth knowing. */
export type CheckLevel = "ok" | "info" | "warning" | "danger";
export type CheckFinding = { id: string; level: CheckLevel; text: string };

export type PendingOperation = {
  id: Hex;
  readyAt: bigint;
  by: Address;
  salt: Hex;
  data: Hex;
  functionName?: string;
  args?: readonly unknown[];
  label?: string;
  /** can be executed now */
  ready: boolean;
};

export type SecurityRoles = {
  admin: Address;
  recovery: Address;
  guardianCount: number;
  /** every guardian; only when `fromBlock` was given (the vault stores no list, it is read from events) */
  guardians?: Address[];
  sessionManager: Address;
  coSigner: Address;
  /** zero before vault 2.3.0 */
  coldWallet: Address;
  evacuator: Address;
};

export type VaultHealth = {
  vault: Address;
  chainId: number;
  version: number;
  implementation: Address;
  setupDone: boolean;
  paused: boolean;
  delay: bigint;
  roles: SecurityRoles;
  assets: { token: Address; balance: bigint; maxPerWindow: bigint; window: number; coSignAbove: bigint; available: bigint }[];
  /** only when `fromBlock` was given */
  pending?: PendingOperation[];
  findings: CheckFinding[];
};

const IMPLEMENTATION_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc";
const TEST_CHAINS = [97, 5611, 11155111];
const MAX_POLICIES_READ = 300n;
const MAX_SESSIONS_READ = 25n;
const FIRST_ENVELOPES = 10;
const SESSION_ID_BASE = 1n << 128n;
const MAX_RELEASES_READ = 300;
/** `RULES()` of the current DexGuard and CompositeGuard; older ones have none. */
const GUARD_RULES = 2n;

const balanceAbi = [
  { type: "function", name: "balanceOf", stateMutability: "view", inputs: [{ name: "a", type: "address" }], outputs: [{ type: "uint256" }] },
] as const;

const guardAbi = [
  { type: "function", name: "RULES", stateMutability: "view", inputs: [], outputs: [{ type: "uint256" }] },
  { type: "function", name: "maxSlippageBps", stateMutability: "view", inputs: [], outputs: [{ type: "uint256" }] },
  { type: "function", name: "children", stateMutability: "view", inputs: [], outputs: [{ type: "address[]" }, { type: "bool[]" }] },
  { type: "function", name: "routers", stateMutability: "view", inputs: [], outputs: [{ type: "address[]" }] },
] as const;

/**
 * Looks at the guards in use, also inside composites: which DexGuards and CompositeGuards still have the older rules, and which
 * routers the DexGuards trade with.
 */
async function lookAtGuards(client: AnyPublicClient, guards: Address[]): Promise<{ old: Address[]; routers: Address[] }> {
  const ask = <T>(address: Address, functionName: string) => readOrAbsent<T>(() => client.readContract({ address, abi: guardAbi, functionName: functionName as never }));
  const old = new Set<Address>();
  const routers = new Set<Address>();
  const seen = new Set<string>();
  for (const queue = [...guards]; queue.length; ) {
    const g = queue.shift()!;
    if (g === zeroAddress || seen.has(g.toLowerCase())) continue;
    seen.add(g.toLowerCase());
    const [children, slippage] = await Promise.all([ask<readonly [readonly Address[], readonly boolean[]]>(g, "children"), ask<bigint>(g, "maxSlippageBps")]);
    if (children === undefined && slippage === undefined) continue; // some other validator
    if (((await ask<bigint>(g, "RULES")) ?? 0n) < GUARD_RULES) old.add(g);
    if (slippage !== undefined) for (const r of (await ask<readonly Address[]>(g, "routers")) ?? []) routers.add(r);
    queue.push(...(children?.[0] ?? []));
  }
  return { old: [...old], routers: [...routers] };
}

const read = <T>(client: AnyPublicClient, address: Address, functionName: string, args: readonly unknown[] = []) =>
  patiently(() => client.readContract({ address, abi: epkVaultAbi, functionName: functionName as never, args: args as never })) as Promise<T>;

type Log = { eventName: string; args: Record<string, unknown> };

const HISTORY = ["RegistrySet", "GuardianSet", "OperationScheduled", "EnvelopeSet", "EnvelopeGuardSet"];

/**
 * The vault's own history of guardians and scheduled changes, in block ranges a public node accepts. Some nodes drop
 * old events without saying so. `RegistrySet` is part of a vault's first transaction, once: only if that is found is the history
 * complete. The guardians found are compared with the count the vault itself keeps, too.
 * `toBlock` is always asked for afresh (cacheTime: 0): viem remembers a block number for some seconds, and a change
 * scheduled a moment ago is exactly the one that must not be missed.
 */
async function historyOf(client: AnyPublicClient, vault: Address, fromBlock: bigint, toBlock: bigint) {
  const events = epkVaultAbi.filter((x) => x.type === "event" && HISTORY.includes(x.name));
  const out: Log[] = [];
  let step = 5_000n;
  for (let from = fromBlock; from <= toBlock; ) {
    const to = from + step - 1n < toBlock ? from + step - 1n : toBlock;
    try {
      out.push(...((await client.getLogs({ address: vault, events: events as never, fromBlock: from, toBlock: to })) as unknown as Log[]));
      from = to + 1n;
      if (step < 5_000n) step *= 2n; // it was only a hiccup, or a rate limit
    } catch (e) {
      if (step <= 50n) throw e;
      step /= 4n;
    }
  }
  if (!out.some((l) => l.eventName === "RegistrySet")) {
    throw new Error("the vault's first event was not found: fromBlock is after the vault's creation, or this node has dropped old events; use another node");
  }
  const seen = [...new Set(out.filter((l) => l.eventName === "GuardianSet").map((l) => getAddress(l.args.guardian as Address)))];
  const [now, count] = await Promise.all([Promise.all(seen.map((g) => read<boolean>(client, vault, "isGuardian", [g]))), read<bigint>(client, vault, "guardianCount")]);
  const guardians = seen.filter((_, k) => now[k]);
  if (BigInt(guardians.length) !== count) {
    throw new Error(`found ${guardians.length} of ${count} guardians: this node has dropped old events; use another node`);
  }
  const envelopes = [...new Set(out.filter((l) => l.eventName.startsWith("Envelope")).map((l) => l.args.envelopeId as bigint))];
  return { guardians, envelopes, seenTo: toBlock, scheduled: out.filter((l) => l.eventName === "OperationScheduled") };
}

/** Who holds which role. Guardians are listed only when `fromBlock` (the vault's creation block or earlier) is given. */
export async function getSecurityRoles(client: AnyPublicClient, vault: Address, fromBlock?: bigint): Promise<SecurityRoles> {
  const roles = await rolesOf(client, vault, Number(await read<bigint>(client, vault, "vaultVersion")));
  if (fromBlock !== undefined) roles.guardians = (await historyOf(client, vault, fromBlock, await client.getBlockNumber({ cacheTime: 0 }))).guardians;
  return roles;
}

async function rolesOf(client: AnyPublicClient, vault: Address, version: number): Promise<SecurityRoles> {
  // the evacuation came with 2.3.0; on a newer vault a failed read is an error, never "not set"
  const since230 = (name: string): Promise<Address> => (version < 20_300 ? Promise.resolve(zeroAddress) : read<Address>(client, vault, name));
  const [admin, recovery, guardianCount, sessionManager, coSigner, coldWallet, evacuator] = await Promise.all([
    read<Address>(client, vault, "admin"),
    read<Address>(client, vault, "recovery"),
    read<bigint>(client, vault, "guardianCount"),
    read<Address>(client, vault, "sessionManager"),
    read<Address>(client, vault, "coSigner"),
    since230("coldWallet"),
    since230("evacuator"),
  ]);
  return { admin, recovery, guardianCount: Number(guardianCount), sessionManager, coSigner, coldWallet, evacuator };
}

/**
 * Every change that is scheduled and could still be executed, oldest first. The list comes from events, and each
 * entry is confirmed in the vault's own storage (executed, cancelled, expired and panicked ones are left out).
 * `fromBlock`: the vault's creation block or earlier; if events are missing this throws rather than return too few.
 */
export async function getPendingOperations(client: AnyPublicClient, vault: Address, fromBlock: bigint): Promise<PendingOperation[]> {
  const { scheduled, seenTo } = await historyOf(client, vault, fromBlock, await client.getBlockNumber({ cacheTime: 0 }));
  return pendingOf(client, vault, scheduled, seenTo);
}

async function pendingOf(client: AnyPublicClient, vault: Address, scheduled: Log[], seenTo: bigint): Promise<PendingOperation[]> {
  const [block, epoch, version] = await Promise.all([
    client.getBlock(),
    read<bigint>(client, vault, "epoch"),
    read<bigint>(client, vault, "vaultVersion"),
  ]);
  const byId = new Map<Hex, Log>();
  for (const l of scheduled) byId.set(l.args.id as Hex, l);
  // Asked at an exact block (see readOperation), never one before the last event. Public nodes keep about a hundred blocks, and a stolen
  // admin key can schedule hundreds of changes for little gas: so not one by one, and every batch at the block that is newest then.
  const stored = await inBatches([...byId.keys()], 10, async (id) => {
    const newest = await client.getBlockNumber({ cacheTime: 0 });
    return readOperation(client, vault, id, newest > seenTo ? newest : seenTo);
  });
  const out: PendingOperation[] = [];
  let k = 0;
  for (const [id, l] of byId) {
    const op = stored[k++];
    if (!op) continue; // executed or cancelled
    if (!op.exempt && (op.epoch !== epoch || op.version !== version)) continue; // ended by a panic or an upgrade
    const readyAt = op.readyAt;
    if (block.timestamp > readyAt + GRACE_PERIOD) continue;
    const data = l.args.data as Hex;
    const call = describeScheduledCall(data);
    out.push({
      id,
      readyAt,
      by: l.args.by as Address,
      salt: l.args.salt as Hex,
      data,
      functionName: call?.functionName,
      args: call?.args,
      label: call ? scheduledCallLabels[call.functionName] : undefined,
      ready: block.timestamp >= readyAt,
    });
  }
  return out.sort((a, b) => (a.readyAt < b.readyAt ? -1 : a.readyAt > b.readyAt ? 1 : 0));
}

/**
 * Check how one vault is set up: roles, limits, version, pending changes. Reads only; nothing is signed or sent.
 *
 * It reports what the chain can prove. It cannot see whether a guardian's Watchtower is running, whether two
 * addresses belong to one person, or whether a key is kept safely: those stay the owner's job.
 *
 * @param fromBlock the vault's creation block (or earlier): also lists the guardians and the pending changes.
 * @param more `routers`: routers and pools your vault uses, besides those in `networks` and in its DexGuards (none of them may
 * be a payee). `envelopes`: ids of session envelopes above 9; with `fromBlock` they are found by themselves.
 */
export async function getVaultHealth(
  client: AnyPublicClient,
  vault: Address,
  fromBlock?: bigint,
  more: { routers?: readonly Address[]; envelopes?: readonly bigint[] } = {},
): Promise<VaultHealth> {
  const findings: CheckFinding[] = [];
  const add = (id: string, level: CheckLevel, text: string) => findings.push({ id, level, text });

  const version = Number(await read<bigint>(client, vault, "vaultVersion"));
  const [chainId, setupDone, paused, delay, registry, tokens, implWord, roles, nextPolicyId, epoch] = await Promise.all([
    client.getChainId(),
    read<boolean>(client, vault, "setupDone"),
    read<boolean>(client, vault, "paused"),
    read<bigint>(client, vault, "delay"),
    read<Address>(client, vault, "registry"),
    read<readonly Address[]>(client, vault, "trackedAssets"),
    patiently(() => client.getStorageAt({ address: vault, slot: IMPLEMENTATION_SLOT })),
    rolesOf(client, vault, version),
    read<bigint>(client, vault, "nextPolicyId"),
    read<bigint>(client, vault, "epoch"),
  ]);
  const history = fromBlock === undefined ? undefined : await historyOf(client, vault, fromBlock, await client.getBlockNumber({ cacheTime: 0 }));
  if (history) roles.guardians = history.guardians;
  const implementation = getAddress(`0x${(implWord ?? "0x").slice(2).padStart(64, "0").slice(24)}`);
  const testChain = TEST_CHAINS.includes(chainId);
  const now = (await patiently(() => client.getBlock())).timestamp;
  const v = (n: number) => `${Math.floor(n / 10_000)}.${Math.floor(n / 100) % 100}.${n % 100}`;

  // ---- state
  if (!setupDone) add("setup", "danger", "Setup is not finished: the admin can still change every rule at once. Run finalizeSetup before funding the vault.");
  else add("setup", "ok", "Setup is finished: loosening a rule goes through the timelock.");
  if (paused) add("paused", "warning", "The vault is paused: no payment can run until the owner unpauses it through the timelock.");

  // ---- release
  // undefined = this registry has no such function (each generation knows more than the one before); a node that fails is an error
  const ask = <T>(functionName: string, args: readonly unknown[] = []) =>
    readOrAbsent<T>(() => client.readContract({ address: registry, abi: epkRegistryAbi, functionName: functionName as never, args: args as never }));
  const [usable, listed, latest, all] = await Promise.all([
    ask<boolean>("isApproved", [implementation]),
    ask<bigint>("versionOf", [implementation]),
    ask<bigint>("latestVersion").then((x) => (x === undefined ? undefined : Number(x))),
    ask<readonly Address[]>("allReleases"),
  ]);
  // older registries cannot list everything: the latest one (if they can name it) and the releases this SDK knows
  const presets = Object.values(networks).flatMap((n) => (n.chainId === chainId ? [n.epk.implementation as Address] : []));
  const latestRelease = all ? undefined : await ask<Address>("latestRelease");
  const candidates = all ? all.slice(-MAX_RELEASES_READ) : [...new Set([...(latestRelease ? [latestRelease] : []), ...presets])];
  const newer = (
    await inBatches(candidates, 10, async (r) => {
      const n = Number((await ask<bigint>("versionOf", [r])) ?? 0n);
      if (n <= version || !(await ask<boolean>("isApproved", [r]))) return undefined;
      return { version: n, urgent: (await ask<boolean>("isUrgent", [r])) === true };
    })
  ).filter((x) => x !== undefined);
  const best = newer.sort((a, b) => a.version - b.version).at(-1);
  const urgent = newer.some((x) => x.urgent);
  if (usable === undefined || listed === undefined || latest === undefined) add("release", "warning", "The vault's release registry did not answer as one.");
  else if (listed === 0n) add("release", "danger", "The code this vault runs is not listed in its registry at all.");
  else if (!usable) add("release", "danger", `The registry no longer approves the code this vault runs (${v(version)}): it was revoked. ${best ? `${v(best.version)} is ready to install.` : "No newer release is ready to install yet: read the release notes, and pause the vault if they say so."}`);
  else if (best) {
    const how = best.urgent ? " and is an URGENT security fix" : urgent ? ", and one of the releases before it is an URGENT security fix" : "";
    add("release", urgent ? "danger" : "warning", `The vault runs ${v(version)}; ${v(best.version)} is ready to install${how}.`);
  } else if (latest > version && (all || latestRelease)) {
    add("release", "info", `The vault runs ${v(version)}. The registry also lists ${v(latest)}, which is not usable: still in its public window, or revoked.`);
  } else if (latest > version) {
    add("release", "warning", `The vault runs ${v(version)}; the registry lists ${v(latest)}. This registry cannot say whether it is ready or an urgent security fix: read the release notes.`);
  } else add("release", "ok", `The vault runs ${v(version)}, the newest release its registry lists.`);

  // ---- roles
  if (roles.guardianCount < 2) add("guardians", "danger", `Only ${roles.guardianCount} guardian(s): at least two independent ones are needed.`);
  else add("guardians", "ok", `${roles.guardianCount} guardians can stop the vault.`);
  if (roles.recovery === zeroAddress) add("recovery", "warning", "No recovery key: if the admin key is lost or stolen, nobody can replace it, and a thief can freeze the vault for good.");
  else add("recovery", "ok", "A recovery key can replace a lost admin.");
  if (version < 20_300) add("cold-wallet", "warning", "This release has no emergency evacuation (it came with 2.3.0).");
  else if (roles.coldWallet === zeroAddress) add("cold-wallet", "warning", "No cold wallet is registered, so the vault cannot be evacuated in an emergency.");
  else add("cold-wallet", "ok", `An evacuation pays the cold wallet ${roles.coldWallet}. Check that you hold its key.`);

  const named: [string, Address][] = [
    ["admin", roles.admin],
    ["recovery key", roles.recovery],
    ["session manager", roles.sessionManager],
    ["co-signer", roles.coSigner],
    ["cold wallet", roles.coldWallet],
    ["evacuator", roles.evacuator],
  ];
  const held = named.filter(([, a]) => a !== zeroAddress);
  const areGuardians = await Promise.all(held.map(([, a]) => read<boolean>(client, vault, "isGuardian", [a])));
  const overlaps: string[] = [];
  held.forEach(([name, a], i) => {
    if (areGuardians[i]) overlaps.push(`${name} = a guardian (${a})`);
    for (const [other, b] of held.slice(i + 1)) if (a.toLowerCase() === b.toLowerCase()) overlaps.push(`${name} = ${other} (${a})`);
  });
  // ---- policies, sessions and envelopes that are in use
  const isLive = (p: readonly unknown[]) => Boolean(p[1]) && p[3] === epoch && (Number(p[2]) === 0 || BigInt(p[2] as number) > now);
  const count = nextPolicyId < MAX_POLICIES_READ ? nextPolicyId : MAX_POLICIES_READ;
  const readPolicy = async (id: bigint) => ({ id, p: await read<readonly unknown[]>(client, vault, "policies", [id]) });
  const allPolicies = await inBatches(Array.from({ length: Number(count) }, (_, i) => BigInt(i)), 25, readPolicy);
  const policies = allPolicies.filter((x) => isLive(x.p));
  const nextSession = SESSION_ID_BASE + (await read<bigint>(client, vault, "nextSessionId")); // the vault counts from 0
  const firstSession = nextSession - MAX_SESSIONS_READ > SESSION_ID_BASE ? nextSession - MAX_SESSIONS_READ : SESSION_ID_BASE;
  const sessionIds = nextSession > firstSession ? Array.from({ length: Number(nextSession - firstSession) }, (_, i) => firstSession + BigInt(i)) : [];
  const sessions: typeof allPolicies = [];
  for (const x of (await inBatches(sessionIds, 25, readPolicy)).filter((y) => isLive(y.p))) {
    const envelope = await read<readonly unknown[]>(client, vault, "envelopes", [(x.p[6] as bigint) - 1n]);
    if (envelope[0] && Number(envelope[3]) === Number(x.p[7])) sessions.push(x); // switching an envelope off ends its sessions
  }
  const called = (id: bigint) => (id >= SESSION_ID_BASE ? `session ${id - SESSION_ID_BASE}` : `policy ${id}`);

  const envelopeIds = [...new Set([...Array.from({ length: FIRST_ENVELOPES }, (_, i) => BigInt(i)), ...(more.envelopes ?? []), ...(history?.envelopes ?? [])])];
  const envelopeGuards =
    version < 20_100
      ? []
      : await inBatches(envelopeIds, 10, async (id) => {
          const [guard, envelope] = await Promise.all([
            read<Address>(client, vault, "envelopeGuard", [id]),
            read<readonly unknown[]>(client, vault, "envelopes", [id]),
          ]);
          return { guard, open: Boolean(envelope[0]) }; // a closed envelope opens no session
        });

  // ---- guards are immutable: an upgraded vault keeps the ones it was given
  const guards = await lookAtGuards(client, [...policies.map((x) => x.p[5] as Address), ...envelopeGuards.filter((e) => e.open).map((e) => e.guard)]);
  const asleep = await lookAtGuards(client, [
    ...allPolicies.filter((x) => x.p[3] === epoch && !isLive(x.p)).map((x) => x.p[5] as Address),
    ...envelopeGuards.filter((e) => !e.open).map((e) => e.guard),
  ]);
  const waiting = asleep.old.filter((g) => !guards.old.includes(g));
  if (guards.old.length) {
    add("old-guard", "danger", `A guard with older rules is in use (${guards.old.join(", ")}): a stolen trading key can swap there and back until the daily limit is gone. Upgrading the vault does not replace guards: deploy new ones and switch the policies and envelopes to them.`);
  }
  if (waiting.length) {
    add("old-guard-asleep", "info", `A guard with older rules (${waiting.join(", ")}) is still set in a closed envelope or in a policy that is switched off or expired: replace it before you switch that on again.`);
  }
  if (nextPolicyId > MAX_POLICIES_READ) add("policies-partial", "info", `Only the first ${MAX_POLICIES_READ} policies were looked at (guards, signing keys).`);
  if (firstSession > SESSION_ID_BASE) add("sessions-partial", "info", `Only the last ${MAX_SESSIONS_READ} sessions were looked at (signing keys).`);
  if (!history && version >= 20_100) {
    add("envelopes-partial", "info", `Guards of session envelopes were checked for the ids 0-${FIRST_ENVELOPES - 1}${more.envelopes?.length ? ` and ${more.envelopes.join(", ")}` : ""} only: pass fromBlock to find all envelopes.`);
  }

  // ---- routers as payees: what lies in a router can be taken by anyone
  const dex = Object.values(networks).find((n) => n.chainId === chainId)?.dex;
  const preset: Address[] = dex ? [dex.pancakeV2Router] : [];
  const known = [...new Map([...preset, ...guards.routers, ...(more.routers ?? [])].map((r) => [r.toLowerCase(), r])).values()];
  const payees = (await inBatches(known, 10, async (r) => ((await read<boolean>(client, vault, "isDestination", [r])) ? [r] : []))).flat();
  const wrapper = dex && (await read<boolean>(client, vault, "isDestination", [dex.wbnb])) ? dex.wbnb : undefined;
  const spenders =
    (payees.length || wrapper) &&
    (await readOrAbsent<boolean>(() => client.readContract({ address: vault, abi: epkVaultAbi, functionName: "isSpender", args: [payees[0] ?? wrapper!] }))) !== undefined;
  const how = spenders
    ? "Allow it with addSpender, then removeDestination."
    : "This release has no list of spenders yet: upgrade the vault first, then allow it with addSpender, then removeDestination.";
  if (wrapper) add("wrapped-destination", "warning", `The wrapped coin's own contract is on the list of payees (${wrapper}): tokens sent to it are lost. ${how}`);
  if (payees.length) {
    add("router-destination", "danger", `A router is on the list of payees (${payees.join(", ")}): a key that may pay can send tokens there, and anyone can take them. ${how}`);
  }
  if (!known.length) {
    add("router-check", "info", "No router of this vault is known, so none was looked for among the payees: pass the routers you use.");
  }

  // ---- the keys that sign payments: hot keys, so they must hold no other role
  const signers = [...new Map([...sessions, ...policies].map((x) => [(x.p[0] as string).toLowerCase(), x])).values()];
  for (const { id, p } of signers) {
    const signer = p[0] as Address;
    const roles = held.filter(([name, a]) => name !== "co-signer" && a.toLowerCase() === signer.toLowerCase()).map(([name]) => name);
    if (await read<boolean>(client, vault, "isGuardian", [signer])) roles.push("a guardian");
    if (roles.length) overlaps.push(`the key that signs payments (${called(id)}) = ${roles.join(", ")} (${signer})`);
  }
  if (overlaps.length) add("separate-keys", "danger", `One key holds two roles: ${overlaps.join("; ")}. Give each role its own key.`);
  else add("separate-keys", "ok", "Every role has its own address, and none of them signs payments.");

  // ---- co-signer: independent of the keys that sign payments?
  if (roles.coSigner !== zeroAddress) {
    const own = (x: { p: readonly unknown[] }) => (x.p[0] as string).toLowerCase() === roles.coSigner.toLowerCase();
    const same = [...policies, ...sessions].filter(own).map((x) => called(x.id));
    if (same.length) add("co-signer", "danger", `The co-signer also signs payments (${same.join(", ")}), so it adds no second approval. Use a separate key on a separate machine.`);
  }

  // ---- limits
  const assets = await Promise.all(
    tokens.map(async (token) => {
      const [a, available, balance] = await Promise.all([
        read<readonly [boolean, number, bigint, bigint, bigint, bigint]>(client, vault, "assets", [token]),
        read<bigint>(client, vault, "availableToSpend", [token]),
        token === zeroAddress ? patiently(() => client.getBalance({ address: vault })) : (patiently(() => client.readContract({ address: token, abi: balanceAbi, functionName: "balanceOf", args: [vault] })) as Promise<bigint>),
      ]);
      return { token, balance, window: Number(a[1]), maxPerWindow: a[3], coSignAbove: a[5], available };
    }),
  );
  if (!assets.length) add("limits", "warning", "No asset is tracked, so the vault cannot pay anything.");
  if (!tokens.includes(zeroAddress) && (await patiently(() => client.getBalance({ address: vault }))) > 0n) {
    add("untracked-native", "warning", "The vault holds native coin that is not tracked: it can neither be paid out nor evacuated. Track it with setAsset(NATIVE, ...).");
  }
  for (const a of assets) {
    const name = a.token === zeroAddress ? "the native coin" : a.token;
    const inADay = a.maxPerWindow + (a.window ? (a.maxPerWindow * 86_400n) / BigInt(a.window) : 0n); // the bucket refills all the time
    if (a.balance > 0n && a.maxPerWindow * 2n >= a.balance) {
      add(`limit:${a.token}`, "warning", `The limit of ${name} does not protect the balance: up to twice the limit (${a.maxPerWindow * 2n}) can leave within the first window, and the vault holds ${a.balance}.`);
    } else if (a.balance > 0n && inADay >= a.balance) {
      add(`limit:${a.token}`, "warning", `The limit of ${name} does not protect the balance for a day: it refills every ${a.window} seconds, so up to ${inADay} can leave within a day, and the vault holds ${a.balance}.`);
    } else {
      add(`limit:${a.token}`, "ok", `${name}: at most ${a.maxPerWindow} at once and ${a.maxPerWindow * 2n} within the first ${a.window} seconds.`);
    }
  }
  const thresholds = assets.filter((a) => a.coSignAbove < maxUint128 && a.coSignAbove < a.maxPerWindow);
  if (roles.coSigner === zeroAddress && thresholds.length) {
    add("co-signer", "warning", "An asset asks for a co-signature above a threshold, but no co-signer is set: such payments cannot run.");
  } else if (roles.coSigner !== zeroAddress && !thresholds.length) {
    add("co-signer", "warning", "A co-signer is set, but no asset has a threshold below its limit: it is never asked.");
  } else if (roles.coSigner === zeroAddress) {
    add("co-signer", "info", "No co-signer: large payments need only the operator's signature.");
  }

  // ---- timelock
  if (!testChain && delay < 86_400n) add("delay", "warning", `The timelock is ${delay} seconds: guardians have less than a day to stop a change made with a stolen admin key.`);
  else add("delay", "ok", `A loosening change waits at least ${delay} seconds.`);

  const health: VaultHealth = { vault, chainId, version, implementation, setupDone, paused, delay, roles, assets, findings };
  if (history) {
    health.pending = await pendingOf(client, vault, history.scheduled, history.seenTo);
    if (health.pending.length === 0) add("pending", "ok", "No change is waiting in the timelock.");
    for (const p of health.pending) {
      add(`pending:${p.id}`, "warning", `Scheduled by ${p.by}: ${p.label ?? p.functionName ?? "an unknown change"}${p.ready ? " (can be executed now)" : ` (from ${new Date(Number(p.readyAt) * 1000).toISOString()})`}. Cancel it if it is not yours.`);
    }
  } else {
    add("pending", "info", "Guardian addresses and pending changes were not read: pass the vault's creation block as fromBlock.");
  }
  add("watchtower", "info", "The chain cannot show whether a guardian is watching. Check the Watchtower's own heartbeat.");
  return health;
}

/** The report as plain text, worst findings first. */
export function formatVaultHealth(h: VaultHealth): string {
  const order: CheckLevel[] = ["danger", "warning", "info", "ok"];
  const mark: Record<CheckLevel, string> = { danger: "[DANGER] ", warning: "[WARNING]", info: "[INFO]   ", ok: "[OK]     " };
  const lines = [...h.findings].sort((a, b) => order.indexOf(a.level) - order.indexOf(b.level)).map((f) => `${mark[f.level]} ${f.text}`);
  return [`EPK vault ${h.vault} on chain ${h.chainId}`, ...lines].join("\n");
}
