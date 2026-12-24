// The whole life of a vault on a local chain (anvil), through the SDK only: examples/v2-lifecycle.ts, checked.
// Starts on the real 2.4.0 code and upgrades to the current build. Needs Foundry and `forge build`; skipped
// without them, unless EPK_REQUIRE_ANVIL is set (CI sets it).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";

import { runLifecycle, withAnvil } from "../../examples/v2-lifecycle.js";

const possible = existsSync("../out/EPKVault.sol/EPKVault.json") && spawnSync("anvil", ["--version"]).status === 0;
const skip = !possible && !process.env.EPK_REQUIRE_ANVIL ? "needs anvil and forge build" : false;

test("a vault's whole life through the SDK", { skip, timeout: 120_000 }, async () => {
  const lines: string[] = [];
  const r = await withAnvil((url) => runLifecycle(url, (l) => lines.push(l)));
  const level = (h: typeof r.final, id: string) => h.findings.find((f) => f.id === id)?.level;

  // set up well: the check finds nothing to fix, except that newer code would be listed later
  assert.deepEqual(r.healthy.findings.filter((f) => f.level === "danger" || f.level === "warning"), []);
  assert.equal(r.healthy.version, 20_400);
  assert.equal(r.healthy.roles.guardians?.length, 2);
  assert.equal(r.healthy.roles.coldWallet, r.coldWallet);

  assert.deepEqual(r.attempts, {
    paid: "paid",
    thiefAddress: "DestinationNotAllowed",
    withoutCoSigner: "CoSignatureRequired",
    withCoSigner: "paid",
    overLimit: "LimitExceeded",
  });
  assert.deepEqual(r.session, { paid: "paid", over: "BudgetExceeded" });

  assert.equal(r.pending.length, 1);
  assert.equal(r.pending[0]!.functionName, "addDestination");
  assert.equal(r.pending[0]!.ready, false);
  assert.equal(r.pendingAfter.length, 0);

  assert.equal(r.upgraded.version, 20_402);
  assert.equal(level(r.upgraded, "release"), "ok");
  assert.deepEqual(r.upgraded.roles, r.healthy.roles);

  assert.equal(r.afterPanic, "IsPaused");
  assert.deepEqual(r.recovered, { admin: true, paid: "paid" });
  assert.deepEqual(r.saved, { tokens: "4895", native: "2", left: "0" });
  assert.equal(r.guardianEvacuation, "NotEvacuator");
  assert.equal(level(r.final, "paused"), "warning");
  assert.equal(lines.length, 10);
});

// ---- the vault check must never turn a failed read into a statement (a mock node, no network)

import { ContractFunctionZeroDataError, maxUint128, zeroAddress, type Hex } from "viem";
import { getPendingOperations, getVaultHealth } from "../../src/v2/index.js";

const A = (n: number) => `0x${n.toString(16).padStart(40, "0")}` as Hex;
const VAULT = A(0xaa), REGISTRY = A(0xbb), IMPL = A(0xcc), SESSIONS = 1n << 128n;
const BORN = { eventName: "RegistrySet", args: { registry: REGISTRY } }; // the first event of every vault
const none = new ContractFunctionZeroDataError({ functionName: "x" }); // what viem says when the contract has no such function

function mock(over: Record<string, unknown> = {}, logs: (from: bigint, to: bigint) => unknown[] = () => []) {
  const vault: Record<string, unknown> = {
    vaultVersion: 20_401n, setupDone: true, paused: false, delay: 86_400n, registry: REGISTRY, trackedAssets: [], nextPolicyId: 1n, epoch: 3n, guardianCount: 2n,
    admin: A(1), recovery: A(2), sessionManager: zeroAddress, coSigner: A(5), coldWallet: A(6), evacuator: zeroAddress, isGuardian: false,
    policies: [A(5), true, 0, 2n, 0n, zeroAddress, 0n, 0], // signed by the co-signer, but ended by a panic (epoch 2)
    isApproved: true, versionOf: 20_401n, latestVersion: 20_401n, latestRelease: IMPL,
    isUrgent: false, isDestination: false, envelopeGuard: zeroAddress, allReleases: [IMPL], isSpender: false, nextSessionId: 0n, envelopes: [true, 0, 0n, 0], ...over,
  };
  const answer = async (a: { functionName: string; args?: readonly unknown[] }) => {
    const x = vault[a.functionName];
    if (x instanceof Error) throw x;
    return typeof x === "function" ? (x as (...p: unknown[]) => unknown)(...(a.args ?? [])) : x;
  };
  return {
    readContract: answer, getChainId: async () => 56, getBlockNumber: async () => 100_000n, getBlock: async () => ({ timestamp: 1_800_000_000n }),
    getStorageAt: async () => `0x${IMPL.slice(2).padStart(64, "0")}`, getBalance: async () => 0n,
    getLogs: async (q: { fromBlock: bigint; toBlock: bigint }) => logs(q.fromBlock, q.toBlock),
  } as never;
}
const finding = async (client: never, id: string) => (await getVaultHealth(client, VAULT)).findings.find((f) => f.id === id);

test("the vault check says nothing it has not read", async () => {
  assert.equal((await finding(mock(), "cold-wallet"))?.level, "ok");
  await assert.rejects(getVaultHealth(mock({ coldWallet: new Error("429") }), VAULT), /429/); // not "no cold wallet"
  await assert.rejects(getVaultHealth(mock({ evacuator: new Error("429") }), VAULT), /429/);
  assert.equal((await finding(mock({ vaultVersion: 20_200n, coldWallet: new Error("no such function"), evacuator: new Error("no such function") }), "cold-wallet"))?.level, "warning");
  // the co-signer's policy was ended by a panic; a live one is reported
  assert.notEqual((await finding(mock(), "co-signer"))?.level, "danger");
  assert.equal((await finding(mock({ policies: [A(5), true, 0, 3n, 0n, zeroAddress, 0n, 0] }), "co-signer"))?.level, "danger");
  // releases
  const one = { latestVersion: 20_500n, allReleases: [IMPL, A(9)], versionOf: (x: Hex) => (x === A(9) ? 20_500n : 20_401n) };
  assert.equal((await finding(mock({ ...one, isApproved: (x: Hex) => x === IMPL }), "release"))?.level, "info");
  assert.equal((await finding(mock(one), "release"))?.level, "warning");
  // an urgent patch is found although a newer feature release is the latest one, and a revoked patch is not offered
  const numbers: Record<string, bigint> = { [IMPL]: 20_401n, [A(9)]: 20_500n, [A(8)]: 20_403n, [A(7)]: 20_404n };
  const listed = { latestVersion: 20_500n, allReleases: [IMPL, A(8), A(7), A(9)], versionOf: (x: Hex) => numbers[x] };
  const urgent = await finding(mock({ ...listed, isApproved: (x: Hex) => x === IMPL || x === A(8), isUrgent: (x: Hex) => x === A(8) }), "release");
  assert.equal(urgent?.level, "danger");
  assert.match(urgent!.text, /2\.4\.3 is ready to install and is an URGENT/);
  assert.equal((await finding(mock({ ...listed, isApproved: (x: Hex) => x === IMPL }), "release"))?.level, "info");
  // an urgent patch below a newer plain release stays urgent
  const below = await finding(mock({ ...listed, isUrgent: (x: Hex) => x === A(8) }), "release");
  assert.equal(below?.level, "danger");
  assert.match(below!.text, /2\.5\.0 is ready to install, and one of the releases before it is an URGENT/);
  // a registry that cannot be read is an error, never "not usable" or "nothing urgent"
  await Promise.all(["isApproved", "versionOf", "latestVersion", "allReleases", "isUrgent"].map((name) =>
    assert.rejects(getVaultHealth(mock({ ...listed, [name]: new Error("429") }), VAULT), /429/, name)));
  // junk with a high number, revoked long ago, does not hide the newest usable release
  const junk = { latestVersion: 30_401n, latestRelease: A(9), allReleases: [IMPL, A(9), A(7)], isApproved: (x: Hex) => x !== A(9), versionOf: (x: Hex) => (x === A(7) ? 20_500n : 20_401n) };
  assert.match((await finding(mock(junk), "release"))!.text, /2\.5\.0 is ready to install/);
  // registries of 2.4.1 and before cannot list their releases, but can name the latest one; the first could not even do that
  assert.equal((await finding(mock({ allReleases: none }), "release"))?.level, "ok");
  const older = { allReleases: none, latestVersion: 20_402n, latestRelease: A(9), versionOf: (x: Hex) => (x === A(9) ? 20_402n : 20_401n) };
  assert.match((await finding(mock({ ...older, isUrgent: (x: Hex) => x === A(9) }), "release"))!.text, /2\.4\.2 is ready to install and is an URGENT/);
  assert.match((await finding(mock({ ...older, latestRelease: none, isUrgent: none }), "release"))!.text, /cannot say whether it is ready/);
  assert.match((await finding(mock({ versionOf: 0n, isApproved: false }), "release"))!.text, /not listed/);
  assert.match((await finding(mock({ isApproved: false }), "release"))!.text, /revoked.*No newer release is ready/);
  assert.match((await finding(mock({ ...one, isApproved: (x: Hex) => x === A(9) }), "release"))!.text, /revoked.*2\.5\.0 is ready to install/);
});

test("a router among the payees is reported", async () => {
  const router = A(0x77);
  const check = async (over = {}) => {
    const { findings } = await getVaultHealth(mock({ isDestination: (x: Hex) => x === router, ...over }), VAULT, undefined, { routers: [router, A(0x78)] });
    return findings.find((x) => x.id === "router-destination");
  };
  const f = await check();
  assert.equal(f?.level, "danger");
  assert.ok(f!.text.includes(router) && !f!.text.includes(A(0x78)));
  assert.doesNotMatch(f!.text, /upgrade the vault first/);
  assert.match((await check({ isSpender: none }))!.text, /upgrade the vault first/); // up to 2.4.1 addSpender cannot work
  assert.equal(await finding(mock(), "router-destination"), undefined);
  assert.match((await finding(mock(), "router-check"))!.text, /pass the routers/); // no router known: said, not passed over
});

test("the keys that sign payments hold no other role", async () => {
  const signedBy = (signer: Hex, over = {}) => mock({ policies: [signer, true, 0, 3n, 0n, zeroAddress, 0n, 0], ...over });
  assert.equal((await finding(signedBy(A(0x50)), "separate-keys"))?.level, "ok");
  assert.match((await finding(signedBy(A(1)), "separate-keys"))!.text, /signs payments \(policy 0\) = .*admin/);
  assert.match((await finding(signedBy(A(0x50), { isGuardian: (x: Hex) => x === A(0x50) }), "separate-keys"))!.text, /a guardian/);
  // a session signed with the co-signer's key, unless its envelope was switched off since
  const session = (generation: number) => mock({
    nextSessionId: 1n, envelopes: [true, 0, 0n, 4],
    policies: (id: bigint) => (id === SESSIONS ? [A(5), true, 1_900_000_000, 3n, 0n, zeroAddress, 2n, generation] : [A(0x50), true, 0, 3n, 0n, zeroAddress, 0n, 0]),
  });
  assert.match((await finding(session(4), "co-signer"))!.text, /session 0/);
  assert.notEqual((await finding(session(3), "co-signer"))?.level, "danger");
  assert.equal(await finding(session(4), "sessions-partial"), undefined);
  // the admin's own key as the key of a session; and more sessions than are read
  const byAdmin = mock({ nextSessionId: 40n, envelopes: [true, 0, 0n, 4], policies: (id: bigint) => (id >= SESSIONS ? [A(1), true, 1_900_000_000, 3n, 0n, zeroAddress, 2n, 4] : [A(0x50), true, 0, 3n, 0n, zeroAddress, 0n, 0]) });
  assert.match((await finding(byAdmin, "separate-keys"))!.text, /signs payments \(session \d+\) = .*admin/);
  assert.equal((await finding(byAdmin, "sessions-partial"))?.level, "info");
});

test("limits: a bucket that refills fast, and native coin nobody tracks", async () => {
  const limit = (seconds: number, max: bigint) => mock({ trackedAssets: [A(0x33)], assets: [true, seconds, 0n, max, 0n, maxUint128], availableToSpend: max, balanceOf: 1_000n });
  const text = async (client: never) => (await finding(client, `limit:${A(0x33)}`))!;
  assert.equal((await text(limit(86_400, 100n))).level, "ok");
  assert.equal((await text(limit(86_400, 500n))).level, "warning");
  assert.match((await text(limit(3_600, 50n))).text, /up to 1250 can leave within a day/);
  const native = mock() as unknown as { getBalance: () => Promise<bigint> };
  native.getBalance = async () => 1n;
  assert.match((await finding(native as never, "untracked-native"))!.text, /neither be paid out nor evacuated/);
  assert.equal(await finding(mock(), "untracked-native"), undefined);
});

test("an upgraded vault that keeps its old guard is reported", async () => {
  const COMPOSITE = A(0x91), DEX = A(0x92), OTHER = A(0x93);
  const guards = (dexRules: unknown, over: Record<string, unknown> = {}) => {
    const answers: Record<string, Record<string, unknown>> = {
      [COMPOSITE]: { children: [[DEX, OTHER], [false, true]], maxSlippageBps: none, RULES: 2n },
      [DEX]: { children: none, maxSlippageBps: 100n, RULES: dexRules, routers: [A(0x77)] },
      [OTHER]: { children: none, maxSlippageBps: none, RULES: none },
    };
    const client = mock({ policies: [A(0x50), true, 0, 3n, 0n, COMPOSITE, 0n, 0], ...over }) as unknown as { readContract: (a: { address: Hex; functionName: string }) => Promise<unknown> };
    const vault = client.readContract;
    client.readContract = async (a) => {
      if (!answers[a.address]) return vault(a);
      const x = answers[a.address]![a.functionName];
      if (x instanceof Error) throw x;
      return x;
    };
    return client as never;
  };
  const old = await finding(guards(none), "old-guard");
  assert.equal(old?.level, "danger");
  assert.ok(old!.text.includes(DEX) && !old!.text.includes(COMPOSITE) && !old!.text.includes(OTHER));
  assert.equal(await finding(guards(2n), "old-guard"), undefined);
  await assert.rejects(getVaultHealth(guards(new Error("429")), VAULT), /429/); // not "no old guard"
  // the routers a DexGuard trades with are known without being passed
  assert.equal((await finding(guards(2n, { isDestination: (x: Hex) => x === A(0x77) }), "router-destination"))?.level, "danger");
  // in a policy that has expired, or in an envelope that is closed, it is no danger yet, but not passed over
  const expired = guards(none, { policies: [A(0x50), true, 1_700_000_000, 3n, 0n, COMPOSITE, 0n, 0] });
  assert.equal(await finding(expired, "old-guard"), undefined);
  assert.equal((await finding(expired, "old-guard-asleep"))?.level, "info");
  // envelopes above 9: named by the caller, or found in the vault's history; without either the check says what it left out
  const at12 = { policies: [A(0x50), true, 0, 3n, 0n, zeroAddress, 0n, 0], envelopeGuard: (id: bigint) => (id === 12n ? DEX : zeroAddress) };
  assert.equal(await finding(guards(none, at12), "old-guard"), undefined);
  assert.match((await finding(guards(none, at12), "envelopes-partial"))!.text, /ids 0-9 only/);
  const told = await getVaultHealth(guards(none, at12), VAULT, undefined, { envelopes: [12n] });
  assert.equal(told.findings.find((f) => f.id === "old-guard")?.level, "danger");
  const history = mock({ ...at12, isGuardian: (x: Hex) => x === A(7) || x === A(8) }, (from) =>
    from === 1n ? [BORN, ...[A(7), A(8)].map((guardian) => ({ eventName: "GuardianSet", args: { guardian } })), { eventName: "EnvelopeGuardSet", args: { envelopeId: 12n } }] : []);
  const plain = (history as unknown as { readContract: (a: { address: Hex; functionName: string }) => Promise<unknown> }).readContract;
  (history as unknown as { readContract: unknown }).readContract = async (a: { address: Hex; functionName: string }) => {
    if (a.address !== DEX) return plain(a);
    if (a.functionName === "maxSlippageBps") return 100n;
    if (a.functionName === "routers") return [A(0x77)];
    throw none;
  };
  const found = await getVaultHealth(history, VAULT, 1n);
  assert.equal(found.findings.find((f) => f.id === "old-guard")?.level, "danger");
  assert.equal(found.findings.find((f) => f.id === "envelopes-partial"), undefined);
});

test("pending changes: missing history is an error, a rate limit is only a pause", async () => {
  await assert.rejects(getPendingOperations(mock(), VAULT, 1n), /first event was not found/); // the node dropped old events silently
  await assert.rejects(getPendingOperations(mock({}, (from) => (from === 1n ? [BORN] : [])), VAULT, 1n), /found 0 of 2 guardians/);
  // guardians that were all put in later than the oldest event the node still has: their number alone would look complete
  const later = mock({ isGuardian: true }, (from) => (from === 1n ? [A(7), A(8)].map((guardian) => ({ eventName: "GuardianSet", args: { guardian } })) : []));
  await assert.rejects(getPendingOperations(later, VAULT, 1n), /first event was not found/);
  let calls = 0;
  const client = mock({ isGuardian: true }, (from) => {
    if (++calls % 9 === 3) throw new Error("429");
    return from === 1n ? [BORN, ...[A(7), A(8)].map((guardian) => ({ eventName: "GuardianSet", args: { guardian } }))] : [];
  });
  assert.deepEqual(await getPendingOperations(client, VAULT, 1n), []);
  assert.ok(calls < 60, `${calls} requests for 100,000 blocks`);
});
