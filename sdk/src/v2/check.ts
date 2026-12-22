import { type Address, type Hex, encodeAbiParameters, getAddress, keccak256, maxUint128, zeroAddress } from "viem";
import type { AnyPublicClient } from "./client.js";

import { epkRegistryAbi } from "./abi/epkRegistryAbi.js";
import { epkVaultAbi } from "./abi/epkVaultAbi.js";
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
const OPERATIONS_SLOT = 16n; // docs/storage-layout: mapping(bytes32 => Operation) operations
const TEST_CHAINS = [97, 5611, 11155111];
const GRACE_PERIOD = 14n * 86_400n;
const MAX_POLICIES_READ = 50n;

const balanceAbi = [
  { type: "function", name: "balanceOf", stateMutability: "view", inputs: [{ name: "a", type: "address" }], outputs: [{ type: "uint256" }] },
] as const;

const read = <T>(client: AnyPublicClient, address: Address, functionName: string, args: readonly unknown[] = []) =>
  client.readContract({ address, abi: epkVaultAbi, functionName: functionName as never, args: args as never }) as Promise<T>;

/** Logs in ranges a public node accepts; a range it refuses is split. */
async function logsOf(client: AnyPublicClient, address: Address, eventName: string, fromBlock: bigint, toBlock: bigint) {
  const event = epkVaultAbi.find((x) => x.type === "event" && x.name === eventName);
  const out: { args: Record<string, unknown>; blockNumber: bigint; logIndex: number }[] = [];
  let step = 5_000n;
  for (let from = fromBlock; from <= toBlock; ) {
    const to = from + step - 1n < toBlock ? from + step - 1n : toBlock;
    try {
      out.push(...((await client.getLogs({ address, event: event as never, fromBlock: from, toBlock: to })) as never[]));
      from = to + 1n;
    } catch (e) {
      if (step === 1n) throw e;
      step = step / 4n > 0n ? step / 4n : 1n;
    }
  }
  return out;
}

/** Who holds which role. Guardians are listed only when `fromBlock` (the vault's creation block or earlier) is given. */
export async function getSecurityRoles(client: AnyPublicClient, vault: Address, fromBlock?: bigint): Promise<SecurityRoles> {
  const optional = (name: string) => read<Address>(client, vault, name).catch((): Address => zeroAddress); // vaults before 2.3.0
  const [admin, recovery, guardianCount, sessionManager, coSigner, coldWallet, evacuator] = await Promise.all([
    read<Address>(client, vault, "admin"),
    read<Address>(client, vault, "recovery"),
    read<bigint>(client, vault, "guardianCount"),
    read<Address>(client, vault, "sessionManager"),
    read<Address>(client, vault, "coSigner"),
    optional("coldWallet"),
    optional("evacuator"),
  ]);
  const roles: SecurityRoles = { admin, recovery, guardianCount: Number(guardianCount), sessionManager, coSigner, coldWallet, evacuator };
  if (fromBlock !== undefined) {
    const latest = await client.getBlockNumber();
    const seen = new Set((await logsOf(client, vault, "GuardianSet", fromBlock, latest)).map((l) => getAddress(l.args.guardian as Address)));
    const all = [...seen];
    const now = await Promise.all(all.map((g) => read<boolean>(client, vault, "isGuardian", [g])));
    roles.guardians = all.filter((_, i) => now[i]);
    if (roles.guardians.length !== roles.guardianCount) {
      throw new Error(`found ${roles.guardians.length} of ${roles.guardianCount} guardians: fromBlock is after the vault's creation, or the node has pruned old events`);
    }
  }
  return roles;
}

/**
 * Every change that is scheduled and could still be executed, oldest first. The list comes from events, and each
 * entry is confirmed in the vault's own storage (executed, cancelled, expired and panicked ones are left out).
 */
export async function getPendingOperations(client: AnyPublicClient, vault: Address, fromBlock: bigint): Promise<PendingOperation[]> {
  const [block, epoch, version] = await Promise.all([
    client.getBlock(),
    read<bigint>(client, vault, "epoch"),
    read<bigint>(client, vault, "vaultVersion"),
  ]);
  const byId = new Map<Hex, { args: Record<string, unknown> }>();
  for (const l of await logsOf(client, vault, "OperationScheduled", fromBlock, block.number as bigint)) byId.set(l.args.id as Hex, l);
  const out: PendingOperation[] = [];
  for (const [id, l] of byId) {
    const slot = BigInt(keccak256(encodeAbiParameters([{ type: "bytes32" }, { type: "uint256" }], [id, OPERATIONS_SLOT])));
    const [w0, w1] = await Promise.all(
      [slot, slot + 1n].map(async (s) => BigInt((await client.getStorageAt({ address: vault, slot: `0x${s.toString(16).padStart(64, "0")}` })) ?? "0x0")),
    );
    const field = (w: bigint, byte: number, bytes: number) => (w >> BigInt(byte * 8)) & ((1n << BigInt(bytes * 8)) - 1n);
    const readyAt = field(w0!, 0, 8);
    const opVersion = field(w1!, 20, 8);
    if (opVersion === 0n) continue; // executed or cancelled
    const exempt = field(w0!, 16, 1) === 1n; // survives a panic and an upgrade
    if (!exempt && (field(w0!, 8, 8) !== epoch || opVersion !== version)) continue;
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
 */
export async function getVaultHealth(client: AnyPublicClient, vault: Address, fromBlock?: bigint): Promise<VaultHealth> {
  const findings: CheckFinding[] = [];
  const add = (id: string, level: CheckLevel, text: string) => findings.push({ id, level, text });

  const [chainId, version, setupDone, paused, delay, registry, tokens, implWord, roles, nextPolicyId] = await Promise.all([
    client.getChainId(),
    read<bigint>(client, vault, "vaultVersion").then(Number),
    read<boolean>(client, vault, "setupDone"),
    read<boolean>(client, vault, "paused"),
    read<bigint>(client, vault, "delay"),
    read<Address>(client, vault, "registry"),
    read<readonly Address[]>(client, vault, "trackedAssets"),
    client.getStorageAt({ address: vault, slot: IMPLEMENTATION_SLOT }),
    getSecurityRoles(client, vault, fromBlock),
    read<bigint>(client, vault, "nextPolicyId"),
  ]);
  const implementation = getAddress(`0x${(implWord ?? "0x").slice(2).padStart(64, "0").slice(24)}`);
  const testChain = TEST_CHAINS.includes(chainId);
  const v = (n: number) => `${Math.floor(n / 10_000)}.${Math.floor(n / 100) % 100}.${n % 100}`;

  // ---- state
  if (!setupDone) add("setup", "danger", "Setup is not finished: the admin can still change every rule at once. Run finalizeSetup before funding the vault.");
  else add("setup", "ok", "Setup is finished: loosening a rule goes through the timelock.");
  if (paused) add("paused", "warning", "The vault is paused: no payment can run until the owner unpauses it through the timelock.");

  // ---- release
  const [usable, latest] = await Promise.all([
    client.readContract({ address: registry, abi: epkRegistryAbi, functionName: "isApproved", args: [implementation] }).catch(() => undefined),
    client.readContract({ address: registry, abi: epkRegistryAbi, functionName: "latestVersion" }).then(Number).catch(() => undefined),
  ]);
  if (usable === undefined || latest === undefined) add("release", "warning", "The vault's release registry did not answer.");
  else if (!usable) add("release", "danger", `The registry no longer approves the code this vault runs (${v(version)}): it was revoked. Read the release notes and upgrade.`);
  else if (latest > version) add("release", "warning", `The vault runs ${v(version)}; the registry lists ${v(latest)}.`);
  else add("release", "ok", `The vault runs ${v(version)}, the newest release its registry lists.`);

  // ---- roles
  if (roles.guardianCount < 2) add("guardians", "danger", `Only ${roles.guardianCount} guardian(s): at least two independent ones are needed.`);
  else add("guardians", "ok", `${roles.guardianCount} guardians can stop the vault.`);
  if (roles.recovery === zeroAddress) add("recovery", "warning", "No recovery key: if the admin key is lost, nobody can replace it.");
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
  if (overlaps.length) add("separate-keys", "danger", `One key holds two roles: ${overlaps.join("; ")}. Give each role its own key.`);
  else add("separate-keys", "ok", "Every role has its own address.");

  // ---- co-signer: independent of the keys that sign payments?
  const count = nextPolicyId < MAX_POLICIES_READ ? nextPolicyId : MAX_POLICIES_READ;
  const policies = await Promise.all(Array.from({ length: Number(count) }, (_, i) => read<readonly unknown[]>(client, vault, "policies", [BigInt(i)])));
  if (roles.coSigner !== zeroAddress) {
    const same = policies.flatMap((p, i) => ((p[0] as string).toLowerCase() === roles.coSigner.toLowerCase() && p[1] ? [i] : []));
    if (same.length) add("co-signer", "danger", `The co-signer also signs payments (policy ${same.join(", ")}), so it adds no second approval. Use a separate key on a separate machine.`);
    if (nextPolicyId > MAX_POLICIES_READ) add("co-signer-partial", "info", `Only the first ${MAX_POLICIES_READ} policies were compared with the co-signer.`);
  }

  // ---- limits
  const assets = await Promise.all(
    tokens.map(async (token) => {
      const [a, available, balance] = await Promise.all([
        read<readonly [boolean, number, bigint, bigint, bigint, bigint]>(client, vault, "assets", [token]),
        read<bigint>(client, vault, "availableToSpend", [token]),
        token === zeroAddress ? client.getBalance({ address: vault }) : (client.readContract({ address: token, abi: balanceAbi, functionName: "balanceOf", args: [vault] }) as Promise<bigint>),
      ]);
      return { token, balance, window: Number(a[1]), maxPerWindow: a[3], coSignAbove: a[5], available };
    }),
  );
  if (!assets.length) add("limits", "warning", "No asset is tracked, so the vault cannot pay anything.");
  for (const a of assets) {
    const name = a.token === zeroAddress ? "the native coin" : a.token;
    if (a.balance > 0n && a.maxPerWindow * 2n >= a.balance) {
      add(`limit:${a.token}`, "warning", `The limit of ${name} does not protect the balance: up to twice the limit (${a.maxPerWindow * 2n}) can leave within the first window, and the vault holds ${a.balance}.`);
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
  if (fromBlock !== undefined) {
    health.pending = await getPendingOperations(client, vault, fromBlock);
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
