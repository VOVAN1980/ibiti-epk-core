// What the SDK makes of a node's own words: a small JSON-RPC server on this machine answers as public nodes do (BSC, opBNB,
// rate limits, internal errors), and viem reads it over HTTP. No network, no chain.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import {
  BaseError, createPublicClient, createWalletClient, decodeFunctionData, encodeAbiParameters, encodeEventTopics, encodeFunctionResult, http, keccak256, parseTransaction, toFunctionSelector, zeroHash,
  type Abi, type Hex,
} from "viem";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";

import {
  EPKEmergency, EPKUpgrader, EPKVaultClient, VaultAdmin, dexGuardAbi, epkRegistryAbi, epkVaultAbi, getPendingOperations, hashOperation, planGuardedSwap, upgradeOperationData, v2RouterAbi, vaultActions,
} from "../../src/v2/index.js";
import { readOrAbsent, saysNo } from "../../src/v2/chain.js";

const A = (n: number) => `0x${n.toString(16).padStart(40, "0")}` as Hex;
const VAULT = A(0xaa), REGISTRY = A(0xbb), IMPL = A(0xcc), GUARD = A(0xdd), ROUTER = A(0xee);
type Fail = { error: { code: number; message: string; data?: Hex }; status?: number };
type Answer = unknown | Fail;
const isFail = (x: unknown): x is Fail => typeof x === "object" && x !== null && "error" in x;

/** A node: `contracts` say what each function returns, `extra` answers other methods. Counts and records what was sent. */
async function node<T>(contracts: Record<Hex, { abi: Abi; answers: Record<string, Answer> }>, extra: Record<string, (params: never) => Answer>, use: (url: string, sent: string[]) => Promise<T>): Promise<T> {
  const sent: string[] = [];
  const reply = (method: string, params: { to: Hex; data: Hex }[]): Answer => {
    if (extra[method]) return extra[method]!(params as never);
    if (method === "eth_chainId") return "0x38";
    if (method === "eth_call") {
      const c = contracts[params[0]!.to.toLowerCase() as Hex];
      if (!c) return "0x";
      const { functionName } = decodeFunctionData({ abi: c.abi, data: params[0]!.data });
      const x = c.answers[functionName];
      if (x === undefined) return "0x";
      return isFail(x) ? x : encodeFunctionResult({ abi: c.abi, functionName, result: x as never });
    }
    return { error: { code: -32601, message: `no ${method}` } };
  };
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", (x) => (body += x));
    req.on("end", () => {
      const q = JSON.parse(body) as { id: number; method: string; params: never[] };
      sent.push(q.method);
      const x = reply(q.method, q.params);
      res.writeHead(isFail(x) ? (x.status ?? 200) : 200, { "content-type": "application/json" });
      res.end(JSON.stringify(isFail(x) ? { jsonrpc: "2.0", id: q.id, error: x.error } : { jsonrpc: "2.0", id: q.id, result: x }));
    });
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  try {
    return await use(`http://127.0.0.1:${(server.address() as AddressInfo).port}`, sent);
  } finally {
    server.close();
  }
}
const chain = (id: number, url = "http://127.0.0.1:1") => ({ id, name: `chain ${id}`, nativeCurrency: { name: "x", symbol: "x", decimals: 18 }, rpcUrls: { default: { http: [url] } } });
const reader = (url: string) => createPublicClient({ transport: http(url, { retryCount: 0 }) });
const wallet = (id: number, url: string) => createWalletClient({ account: privateKeyToAccount(generatePrivateKey()), chain: chain(id, url), transport: http(url, { retryCount: 0 }) });

test("a contract that says no is told from a node that fails", async () => {
  const ask = (answer: Answer) =>
    node({ [VAULT]: { abi: epkVaultAbi as Abi, answers: { isSpender: answer } } }, {}, (url) =>
      readOrAbsent<boolean>(() => reader(url).readContract({ address: VAULT, abi: epkVaultAbi, functionName: "isSpender", args: [A(1)] })));
  assert.equal(await ask(true), true);
  // the contract has no such function
  assert.equal(await ask(undefined), undefined); // an empty answer
  assert.equal(await ask({ error: { code: 3, message: "execution reverted", data: "0x" } }), undefined); // BSC
  assert.equal(await ask({ error: { code: -32000, message: "execution reverted" } }), undefined); // opBNB: no code 3, no data
  assert.equal(await ask({ error: { code: -32603, message: "VM Exception while processing transaction: revert" } }), undefined);
  assert.equal(await ask({ error: { code: 3, message: "execution reverted", data: toFunctionSelector("BadCalldata()") } }), undefined);
  // the node failed: never an answer
  const failures: Fail[] = [
    { error: { code: -32603, message: "Internal error" } },
    { error: { code: -32005, message: "limit exceeded" }, status: 429 },
    { error: { code: -32000, message: "header not found" } },
    { error: { code: -32000, message: "missing trie node" } },
    { error: { code: -32601, message: "the method eth_call does not exist" } },
  ];
  for (const f of failures) await assert.rejects(ask(f), (e) => !saysNo(e), f.error.message);
});

test("the client may come from another copy of viem", async () => {
  const { createRequire } = await import("node:module");
  const cjs = createRequire(import.meta.url)("viem") as typeof import("viem"); // viem's CommonJS build: other classes, same names
  assert.notEqual(cjs.BaseError, BaseError);
  const ask = (answer: Answer) =>
    node({ [VAULT]: { abi: epkVaultAbi as Abi, answers: { isSpender: answer } } }, {}, (url) => {
      const client = cjs.createPublicClient({ transport: cjs.http(url, { retryCount: 0 }) });
      return readOrAbsent<boolean>(() => client.readContract({ address: VAULT, abi: epkVaultAbi, functionName: "isSpender", args: [A(1)] }));
    });
  assert.equal(await ask(undefined), undefined);
  assert.equal(await ask({ error: { code: 3, message: "execution reverted", data: "0x" } }), undefined);
  assert.equal(await ask({ error: { code: -32000, message: "execution reverted" } }), undefined);
  await assert.rejects(ask({ error: { code: -32603, message: "Internal error" } }));
});

test("a read is tried again when the node only hiccups", async () => {
  let calls = 0;
  const answers = { get isSpender() { return ++calls < 3 ? { error: { code: -32603, message: "Internal error" } } : true; } };
  const out = await node({ [VAULT]: { abi: epkVaultAbi as Abi, answers } }, {}, (url) =>
    readOrAbsent<boolean>(() => reader(url).readContract({ address: VAULT, abi: epkVaultAbi, functionName: "isSpender", args: [A(1)] })));
  assert.equal(out, true);
  assert.equal(calls, 3);
});

test("nothing is sent with a wallet that is on another chain", async () => {
  await node({ [VAULT]: { abi: epkVaultAbi as Abi, answers: { setupDone: true } } }, {}, async (url, sent) => {
    const wrong = wallet(97, url);
    await assert.rejects(new EPKEmergency(VAULT, reader(url), wrong).panic(), /wallet is on chain 97, but the public client reads chain 56/);
    await assert.rejects(new VaultAdmin(VAULT, reader(url), wrong).finalizeSetup(), /chain 97/);
    await assert.rejects(new EPKUpgrader(VAULT, reader(url), wrong).schedule(IMPL, zeroHash), /chain 97/);
    await assert.rejects(new EPKUpgrader(VAULT, reader(url), wrong).execute(IMPL, zeroHash), /chain 97/);
    const client = new EPKVaultClient({ address: VAULT, publicClient: reader(url), walletClient: wrong });
    const sends = [
      () => client.cancel(zeroHash), () => client.schedule("0x12345678", zeroHash), () => client.executeScheduled("0x12345678", zeroHash),
      () => client.openSession({ envelopeId: 1n, signer: A(1), agent: A(2), validUntil: 1n }),
      () => client.execute({ policyId: 0n, calls: [], deadline: 1n, signature: "0x" }),
    ];
    for (const send of sends) await assert.rejects(send(), /chain 97/, send.toString());
    assert.ok(!sent.some((m) => m.startsWith("eth_send")), sent.join());
  });
});

test("a batch is sent with more gas than the estimate", async () => {
  let raw: Hex | undefined;
  const extra = {
    eth_estimateGas: () => "0x186a0", eth_getTransactionCount: () => "0x0", eth_gasPrice: () => "0x3b9aca00",
    eth_getBlockByNumber: () => ({ number: "0x64", timestamp: "0x6b49d200", transactions: [] }),
    eth_sendRawTransaction: (([x]: [Hex]) => { raw = x; return zeroHash; }) as never,
  };
  await node({ [VAULT]: { abi: epkVaultAbi as Abi, answers: {} } }, extra, async (url) => {
    const client = new EPKVaultClient({ address: VAULT, publicClient: reader(url), walletClient: wallet(56, url) });
    const batch = { policyId: 0n, calls: [], deadline: 1n, signature: "0x" as Hex };
    await client.execute(batch);
    assert.equal(parseTransaction(raw!).gas, 120_000n);
    await client.execute({ ...batch, gas: 777_000n });
    assert.equal(parseTransaction(raw!).gas, 777_000n);
  });
});

test("addSpender is refused for a vault whose release does not know it", async () => {
  const answers = { setupDone: true, isSpender: { error: { code: -32000, message: "execution reverted" } } };
  await node({ [VAULT]: { abi: epkVaultAbi as Abi, answers } }, {}, async (url, sent) => {
    await assert.rejects(new VaultAdmin(VAULT, reader(url), wallet(56, url)).apply([vaultActions.addSpender(ROUTER)]), /upgrade the vault first/);
    assert.ok(!sent.some((m) => m.startsWith("eth_send")));
  });
});

test("the state of an upgrade comes from the vault's storage, not from events a node may have dropped", async () => {
  const id = hashOperation(upgradeOperationData(IMPL), zeroHash);
  const slot = BigInt(keccak256(encodeAbiParameters([{ type: "bytes32" }, { type: "uint256" }], [id, 16n])));
  const READY = 1_800_000_000n;
  const state = (o: { now: bigint; epoch?: bigint; version?: bigint; stored?: boolean | "late"; event?: boolean }) => {
    const word0 = READY | ((o.epoch ?? 3n) << 64n);
    const word1 = (o.version ?? 20_401n) << 160n;
    const event = {
      address: VAULT, blockNumber: "0x1", logIndex: "0x0", transactionIndex: "0x0", transactionHash: zeroHash, blockHash: zeroHash, removed: false,
      topics: encodeEventTopics({ abi: epkVaultAbi, eventName: "OperationScheduled", args: { id, by: A(1) } }),
      data: encodeAbiParameters([{ type: "bytes" }, { type: "bytes32" }, { type: "uint64" }], ["0x", zeroHash, READY]),
    };
    return node(
      {
        [VAULT]: { abi: epkVaultAbi as Abi, answers: { registry: REGISTRY, vaultVersion: 20_401n, epoch: 3n } },
        [REGISTRY]: { abi: epkRegistryAbi as Abi, answers: { releases: [20_402n, READY - 1_000n, false, zeroHash], versionOf: 20_402n, isApproved: true, isUrgent: false } },
      },
      {
        eth_blockNumber: () => "0x64",
        eth_getStorageAt: (([, s, at]: [Hex, Hex, string]) => {
          const w = o.stored === false || (o.stored === "late" && at === "latest") ? 0n : BigInt(s) === slot ? word0 : BigInt(s) === slot + 1n ? word1 : 0n;
          return `0x${w.toString(16).padStart(64, "0")}`;
        }) as never,
        eth_getLogs: () => (o.event ? [event] : []),
        eth_getBlockByNumber: () => ({ number: "0x64", timestamp: `0x${o.now.toString(16)}`, transactions: [] }),
      },
      async (url) => (await new EPKUpgrader(VAULT, reader(url)).status(IMPL, zeroHash, 1n)).state,
    );
  };
  assert.equal(await state({ now: READY - 1n }), "waiting"); // although no event was found
  assert.equal(await state({ now: READY }), "ready");
  assert.equal(await state({ now: READY + 14n * 86_400n + 1n }), "expired");
  assert.equal(await state({ now: READY, epoch: 2n }), "cancelled"); // a panic since
  assert.equal(await state({ now: READY, version: 20_400n }), "cancelled"); // another upgrade since
  assert.equal(await state({ now: READY, stored: false, event: true }), "cancelled");
  assert.equal(await state({ now: READY, stored: false }), "not-scheduled");
  assert.equal(await state({ now: READY - 1n, stored: "late", event: true }), "waiting"); // the machine asked first was a block behind
});

test("hundreds of junk changes do not hide the one that is waiting, on a node that keeps a hundred blocks", async () => {
  const ids = Array.from({ length: 300 }, (_, i) => keccak256(`0x${(i + 1).toString(16).padStart(64, "0")}`));
  const waiting = ids[299]!;
  const slot = BigInt(keccak256(encodeAbiParameters([{ type: "bytes32" }, { type: "uint256" }], [waiting, 16n])));
  const READY = 1_800_000_000n;
  const at = { address: VAULT, blockNumber: "0x1", logIndex: "0x0", transactionIndex: "0x0", transactionHash: zeroHash, blockHash: zeroHash, removed: false };
  const logs = [
    { ...at, topics: encodeEventTopics({ abi: epkVaultAbi, eventName: "RegistrySet", args: { registry: REGISTRY } }), data: "0x" },
    { ...at, topics: encodeEventTopics({ abi: epkVaultAbi, eventName: "GuardianSet", args: { guardian: A(1) } }), data: encodeAbiParameters([{ type: "bool" }], [true]) },
    ...ids.map((id) => ({
      ...at,
      topics: encodeEventTopics({ abi: epkVaultAbi, eventName: "OperationScheduled", args: { id, by: A(2) } }),
      data: encodeAbiParameters([{ type: "bytes" }, { type: "bytes32" }, { type: "uint64" }], ["0x", zeroHash, READY]),
    })),
  ];
  let head = 1_000, asked = 0;
  const pending = await node(
    { [VAULT]: { abi: epkVaultAbi as Abi, answers: { vaultVersion: 20_401n, epoch: 3n, guardianCount: 1n, isGuardian: true } } },
    {
      eth_blockNumber: () => `0x${head.toString(16)}`,
      eth_getLogs: () => logs,
      eth_getBlockByNumber: () => ({ number: `0x${head.toString(16)}`, timestamp: `0x${(READY - 1n).toString(16)}`, transactions: [] }),
      eth_getStorageAt: (([, s, block]: [Hex, Hex, Hex]) => {
        if (++asked % 2 === 0) head++; // time goes by
        if (Number(block) < head - 100) return { error: { code: -32000, message: "missing trie node" } };
        const w = BigInt(s) === slot ? READY | (3n << 64n) : BigInt(s) === slot + 1n ? 20_401n << 160n : 0n;
        return `0x${w.toString(16).padStart(64, "0")}`;
      }) as never,
    },
    (url) => getPendingOperations(reader(url), VAULT, 1n),
  );
  assert.deepEqual(pending.map((x) => x.id), [waiting]);
  assert.equal(asked, 600);
});

test("a guarded swap is planned whenever the guard would accept it", async () => {
  const plan = (quote: bigint, over: { path?: Hex[]; bufferBps?: bigint } = {}) =>
    node(
      {
        [GUARD]: { abi: dexGuardAbi as Abi, answers: { minimumOut: 5_940n, maxDeadline: 600n } },
        [ROUTER]: { abi: v2RouterAbi as unknown as Abi, answers: { getAmountsOut: [1_000n, quote] } },
      },
      { eth_getBlockByNumber: () => ({ number: "0x64", timestamp: "0x6b49d200", transactions: [] }) },
      (url) => planGuardedSwap({ publicClient: reader(url), guard: GUARD, router: ROUTER, vault: VAULT, path: [A(1), A(2)], amountIn: 1_000n, ...over }),
    );
  assert.equal((await plan(6_000n)).minOut, 5_994n); // the quote less 0.1 %
  assert.equal((await plan(5_942n)).minOut, 5_940n); // less the buffer it would be below the guard's minimum: the minimum itself
  await assert.rejects(plan(5_939n), /PriceTooLow/);
  await assert.rejects(plan(6_000n, { path: [A(1), A(2), A(1)] }), /twice in the path/);
  await assert.rejects(plan(6_000n, { path: [A(1), A(2), A(3), A(4), A(5)] }), /2 to 4 tokens/);
  await assert.rejects(plan(6_000n, { bufferBps: 10_001n }), /bufferBps/);
  await assert.rejects(plan(6_000n, { bufferBps: -1n }), /bufferBps/);
});
