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

  assert.equal(r.upgraded.version, 20_401);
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

import { ContractFunctionZeroDataError, zeroAddress, type Hex } from "viem";
import { getPendingOperations, getVaultHealth } from "../../src/v2/index.js";

const A = (n: number) => `0x${n.toString(16).padStart(40, "0")}` as Hex;
const VAULT = A(0xaa), REGISTRY = A(0xbb), IMPL = A(0xcc);

function mock(over: Record<string, unknown> = {}, logs: (from: bigint, to: bigint) => unknown[] = () => []) {
  const vault: Record<string, unknown> = {
    vaultVersion: 20_401n, setupDone: true, paused: false, delay: 86_400n, registry: REGISTRY, trackedAssets: [], nextPolicyId: 1n, epoch: 3n, guardianCount: 2n,
    admin: A(1), recovery: A(2), sessionManager: zeroAddress, coSigner: A(5), coldWallet: A(6), evacuator: zeroAddress, isGuardian: false,
    policies: [A(5), true, 0, 2n, 0n, zeroAddress, 0n, 0], // signed by the co-signer, but ended by a panic (epoch 2)
    isApproved: true, versionOf: 20_401n, latestVersion: 20_401n, latestRelease: IMPL,
    releaseOf: zeroAddress, isUrgent: false, isDestination: false, envelopeGuard: zeroAddress, allReleases: [IMPL], ...over,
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
  assert.equal((await finding(mock({ latestVersion: 20_500n, latestRelease: A(9), isApproved: (x: Hex) => x === IMPL }), "release"))?.level, "info");
  assert.equal((await finding(mock({ latestVersion: 20_500n, latestRelease: A(9) }), "release"))?.level, "warning");
  // an urgent patch is found although a newer feature release is the latest one, and a revoked patch is not offered
  const listed = { latestVersion: 20_500n, latestRelease: A(9), releaseOf: (v: bigint) => (v === 20_403n ? A(8) : v === 20_404n ? A(7) : zeroAddress) };
  const urgent = await finding(mock({ ...listed, isApproved: (x: Hex) => x === IMPL || x === A(8), isUrgent: (x: Hex) => x === A(8) }), "release");
  assert.equal(urgent?.level, "danger");
  assert.match(urgent!.text, /2\.4\.3 is ready to install and is an URGENT/);
  assert.equal((await finding(mock({ ...listed, isApproved: (x: Hex) => x === IMPL }), "release"))?.level, "info");
  // junk with a high number, revoked long ago, does not hide the newest usable release
  const junk = { latestVersion: 30_401n, latestRelease: A(9), allReleases: [IMPL, A(9), A(7)], isApproved: (x: Hex) => x !== A(9), versionOf: (x: Hex) => (x === A(7) ? 20_500n : 20_401n) };
  assert.match((await finding(mock(junk), "release"))!.text, /2\.5\.0 is ready to install/);
  // registries of 2.4.1 and before have no releaseOf
  assert.equal((await finding(mock({ releaseOf: new Error("no such function") }), "release"))?.level, "ok");
  assert.match((await finding(mock({ versionOf: 0n, isApproved: false }), "release"))!.text, /not listed/);
  assert.match((await finding(mock({ isApproved: false }), "release"))!.text, /revoked/);
});

test("a router among the payees is reported", async () => {
  const router = A(0x77);
  const health = await getVaultHealth(mock({ isDestination: (x: Hex) => x === router }), VAULT, undefined, [router, A(0x78)]);
  const f = health.findings.find((x) => x.id === "router-destination");
  assert.equal(f?.level, "danger");
  assert.ok(f!.text.includes(router) && !f!.text.includes(A(0x78)));
  assert.equal(await finding(mock(), "router-destination"), undefined);
});

test("an upgraded vault that keeps its old guard is reported", async () => {
  const COMPOSITE = A(0x91), DEX = A(0x92), OTHER = A(0x93);
  const none = new ContractFunctionZeroDataError({ functionName: "x" });
  const guards = (dexRules: unknown, over = {}) => {
    const answers: Record<string, Record<string, unknown>> = {
      [COMPOSITE]: { children: [[DEX, OTHER], [false, true]], maxSlippageBps: none, RULES: 2n },
      [DEX]: { children: none, maxSlippageBps: 100n, RULES: dexRules },
      [OTHER]: { children: none, maxSlippageBps: none, RULES: none },
      ...over,
    };
    const client = mock({ policies: [A(1), true, 0, 3n, 0n, COMPOSITE, 0n, 0] }) as unknown as { readContract: (a: { address: Hex; functionName: string }) => Promise<unknown> };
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
});

test("pending changes: missing history is an error, a rate limit is only a pause", async () => {
  await assert.rejects(getPendingOperations(mock(), VAULT, 1n), /found 0 of 2 guardians/); // the node dropped old events silently
  let calls = 0;
  const client = mock({ isGuardian: true }, (from) => {
    if (++calls % 9 === 3) throw new Error("429");
    return from === 1n ? [A(7), A(8)].map((guardian) => ({ eventName: "GuardianSet", args: { guardian } })) : [];
  });
  assert.deepEqual(await getPendingOperations(client, VAULT, 1n), []);
  assert.ok(calls < 60, `${calls} requests for 100,000 blocks`);
});
