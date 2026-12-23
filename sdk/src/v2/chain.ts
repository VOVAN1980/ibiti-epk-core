import { type Address, type Hex, encodeAbiParameters, keccak256 } from "viem";
import type { AnyPublicClient } from "./client.js";

/** viem's names for "the answer was empty or too short": what a contract without such a function (or no contract) gives. */
const NO_ANSWER = ["ContractFunctionZeroDataError", "AbiDecodingZeroDataError", "AbiDecodingDataSizeTooSmallError"];

/**
 * Did the CONTRACT say no (it has no such function, or it reverted), or did the NODE fail? Only the first is an answer. viem
 * turns some node failures (-32603 "Internal error") into "reverted", and some reverts (-32000 without data) into unknown
 * errors, so the node's own code and words decide. The client may come from another copy of viem than this SDK's (a linked
 * package, CommonJS), so errors are known by their names, not by `instanceof`.
 */
export function saysNo(e: unknown): boolean {
  const walk = (e as { walk?: (f: (x: unknown) => boolean) => unknown } | undefined)?.walk;
  if (typeof walk !== "function") return false;
  let no = false;
  walk.call(e, (x) => {
    const { name, code, details, data } = x as { name?: unknown; code?: unknown; details?: unknown; data?: unknown };
    if (NO_ANSWER.includes(name as string)) no = true;
    if (code === 3) no = true;
    if (typeof details === "string" && /\brevert(ed)?\b|invalid opcode|stack underflow/i.test(details)) no = true;
    if (typeof data === "string" && /^0x[0-9a-f]{8,}$/i.test(data)) no = true; // revert data
    return false;
  });
  return no;
}

/** A read that is tried again twice when the node fails; public nodes limit how many requests they take at once. */
export async function patiently<T>(read: () => Promise<T>): Promise<T> {
  for (let k = 0; ; k++) {
    try {
      return await read();
    } catch (e) {
      if (k === 2 || saysNo(e)) throw e;
      await new Promise((done) => setTimeout(done, 250 * 3 ** k));
    }
  }
}

/** The answer, or undefined if the contract has no such function. A node that fails stays an error, never an answer. */
export async function readOrAbsent<T>(read: () => Promise<unknown>): Promise<T | undefined> {
  try {
    return (await patiently(read)) as T;
  } catch (e) {
    if (saysNo(e)) return undefined;
    throw e;
  }
}

/** `f` for every item, a few at a time. */
export async function inBatches<A, B>(items: readonly A[], size: number, f: (item: A, index: number) => Promise<B>): Promise<B[]> {
  const out: B[] = [];
  for (let k = 0; k < items.length; k += size) out.push(...(await Promise.all(items.slice(k, k + size).map((x, i) => f(x, k + i)))));
  return out;
}

/**
 * Refuse to send with a wallet that is on another chain than the client that reads: at the same address there may be nothing on
 * the other chain, so the transaction would "succeed" and stop nothing.
 */
export async function requireSameChain(publicClient: AnyPublicClient, walletClient: { chain?: { id: number } | undefined }): Promise<void> {
  const reads = await publicClient.getChainId();
  const sends = walletClient.chain?.id;
  if (sends !== undefined && sends !== reads) throw new Error(`the wallet is on chain ${sends}, but the public client reads chain ${reads}: use clients of the same chain`);
}

const OPERATIONS_SLOT = 16n; // docs/storage-layout: mapping(bytes32 => Operation) operations
/** How long a ready change stays executable. */
export const GRACE_PERIOD = 14n * 86_400n;

export type StoredOperation = { readyAt: bigint; epoch: bigint; exempt: boolean; version: bigint };

/**
 * A scheduled change as the vault itself stores it; undefined = never scheduled, executed or cancelled. `blockNumber`: the block at
 * which that is asked. Behind one address there may be several machines, and one that is a block behind would not know a change
 * scheduled a moment ago; asked for a block it does not have, it answers with an error instead.
 */
export async function readOperation(client: AnyPublicClient, vault: Address, id: Hex, blockNumber?: bigint): Promise<StoredOperation | undefined> {
  const slot = BigInt(keccak256(encodeAbiParameters([{ type: "bytes32" }, { type: "uint256" }], [id, OPERATIONS_SLOT])));
  const [w0, w1] = await Promise.all(
    [slot, slot + 1n].map(async (s) =>
      BigInt((await patiently(() => client.getStorageAt({ address: vault, slot: `0x${s.toString(16).padStart(64, "0")}`, blockNumber }))) ?? "0x0"),
    ),
  );
  const field = (w: bigint, byte: number, bytes: number) => (w >> BigInt(byte * 8)) & ((1n << BigInt(bytes * 8)) - 1n);
  const version = field(w1!, 20, 8);
  if (version === 0n) return undefined;
  return { readyAt: field(w0!, 0, 8), epoch: field(w0!, 8, 8), exempt: field(w0!, 16, 1) === 1n, version };
}
