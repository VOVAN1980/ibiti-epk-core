// The whole life of a customer's vault, on a local chain: create it, give every role its own key, set limits,
// let the bot pay, stop a stolen admin key, upgrade, panic, recover a lost admin, evacuate to the cold wallet.
// Needs Foundry (`anvil`) and the contracts built once (`forge build` in the repository root). No real keys, no
// real funds, no network: every key below is generated for this run and gone afterwards.
//
//   npm run example:v2-lifecycle
//
// Time: the local chain runs the PRODUCTION delays (1-day timelock here, 7-day release window) and jumps over the
// waiting. In production you keep the keys on different machines or hardware wallets, never in one script.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";
import {
  type Address, type Hex, createPublicClient, createTestClient, createWalletClient, defineChain, encodeFunctionData, formatEther,
  getAddress, http, keccak256, parseAbi, parseEther, toBytes,
} from "viem";
import { generatePrivateKey, mnemonicToAccount, privateKeyToAccount } from "viem/accounts";
import {
  EPKEmergency, EPKFactoryClient, EPKUpgrader, EPKVaultClient, NATIVE, VaultAdmin, explainEpkError, findRevertData,
  formatVaultHealth, getPendingOperations, getVaultHealth, selector, vaultActions, epkVaultFactoryAbi, epkRegistryAbi,
} from "../src/v2/index.js";

const ROOT = new URL("../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
const artifact = (path: string) => JSON.parse(read(`out/${path}`)) as { abi: unknown[]; bytecode: { object: Hex } };
const erc20 = parseAbi([
  "function transfer(address to, uint256 amount) returns (bool)",
  "function balanceOf(address a) view returns (uint256)",
  "function mint(address to, uint256 amount)", // the demo token only
]);
const DAY = 86_400;

export async function runLifecycle(rpcUrl: string, log: (line: string) => void = console.log) {
  const chain = defineChain({ id: 31337, name: "local", nativeCurrency: { name: "Test", symbol: "TEST", decimals: 18 }, rpcUrls: { default: { http: [rpcUrl] } } });
  const transport = http(rpcUrl);
  const publicClient = createPublicClient({ chain, transport, pollingInterval: 50, cacheTime: 60_000 }); // a block number viem remembers must not hide a fresh change
  const time = createTestClient({ chain, transport, mode: "anvil" });
  const wait = async (seconds: number) => {
    await time.increaseTime({ seconds });
    await time.mine({ blocks: 1 });
  };
  const wallet = (account: ReturnType<typeof privateKeyToAccount>) => createWalletClient({ account, chain, transport, pollingInterval: 50 });
  const bank = createWalletClient({ account: mnemonicToAccount("test test test test test test test test test test test junk"), chain, transport }); // anvil's own rich account
  const newKey = async (gas = "1") => {
    const w = wallet(privateKeyToAccount(generatePrivateKey()));
    if (gas !== "0") await publicClient.waitForTransactionReceipt({ hash: await bank.sendTransaction({ to: w.account.address, value: parseEther(gas) }) });
    return w;
  };
  const deploy = async (abi: unknown[], bytecode: Hex, args: unknown[] = []) => {
    const hash = await bank.deployContract({ abi: abi as never, bytecode, args: args as never } as never);
    return getAddress((await publicClient.waitForTransactionReceipt({ hash })).contractAddress as Address);
  };

  // ---- 0. what IBITI Labs publishes on a network: a release, a registry, a factory (here: the real 2.4.0 code)
  const council = (await newKey("0")).account.address;
  const release = artifact("EPKVault.sol/EPKVault.json");
  const oldVault = await deploy([], read("test/v2/fixtures/EPKVault-2.4.0.creation.hex").trim() as Hex);
  const registry = await deploy([...epkRegistryAbi], artifact("EPKRegistry.sol/EPKRegistry.json").bytecode.object, [bank.account.address, oldVault, council]);
  const factory = await deploy([...epkVaultFactoryAbi], artifact("EPKVaultFactory.sol/EPKVaultFactory.json").bytecode.object, [oldVault, registry]);
  const demo = artifact("EPKDemoToken.sol/EPKDemoToken.json");
  const token = await deploy(demo.abi, demo.bytecode.object);

  // ---- 1. create: one key per role
  const admin = await newKey();
  const guardian = await newKey();
  const watchtower = await newKey(); // the second guardian: a service that watches day and night
  const recovery = await newKey();
  const bot = await newKey();
  const sessionManager = await newKey();
  const agent = await newKey();
  const coSigner = await newKey("0"); // only signs, never sends
  const evacuator = await newKey();
  const treasury = (await newKey("0")).account.address;
  const coldWallet = (await newKey("0")).account.address;
  const createdAt = await publicClient.getBlockNumber();
  const { vault } = await new EPKFactoryClient(factory, publicClient, admin).createVault({
    guardians: [guardian.account.address, watchtower.account.address],
    delay: BigInt(DAY),
    recovery: recovery.account.address,
    salt: keccak256(toBytes("my first vault")),
  });
  log(`1. created      vault ${vault}`);

  // ---- 2. configure during setup (no waiting), then close the setup
  const owner = new VaultAdmin(vault, publicClient, admin);
  const { policyIds } = await owner.apply([
    vaultActions.setAsset(token, parseEther("100"), DAY, parseEther("60")), // at most 100 at once, 200 within the first day
    vaultActions.setAsset(NATIVE, parseEther("0.1"), DAY),
    vaultActions.addDestination(treasury),
    vaultActions.setCoSigner(coSigner.account.address), // payments above 60 need it
    vaultActions.setSessionManager(sessionManager.account.address),
    vaultActions.setColdWallet(coldWallet),
    vaultActions.setEvacuator(evacuator.account.address),
    vaultActions.createPolicy(bot.account.address, 0, 0n),
    vaultActions.setEnvelope(1n, true, 7 * DAY, 0n),
    vaultActions.setEnvelopeCall(1n, token, selector("transfer(address,uint256)")),
    vaultActions.setEnvelopeBudgetCap(1n, token, parseEther("10")),
  ]);
  const policy = policyIds[0]!;
  await owner.apply([vaultActions.setAgent(policy, bot.account.address), vaultActions.setCall(policy, token, selector("transfer(address,uint256)"))]);
  await owner.finalizeSetup();
  await publicClient.waitForTransactionReceipt({ hash: await bank.writeContract({ address: token, abi: erc20, functionName: "mint", args: [vault, parseEther("5000")] }) });
  await publicClient.waitForTransactionReceipt({ hash: await bank.sendTransaction({ to: vault, value: parseEther("2") }) });
  const healthy = await getVaultHealth(publicClient, vault, createdAt);
  log(`2. configured   ${healthy.findings.filter((f) => f.level === "danger" || f.level === "warning").length} problems found by the vault check`);

  // ---- 3. the bot pays; a stolen bot key does not get further
  const pay = async (id: bigint, who: typeof bot, to: Address, amount: string, approve = false) => {
    const client = new EPKVaultClient({ address: vault, publicClient, walletClient: who });
    const calls = [{ target: token, value: 0n, data: encodeFunctionData({ abi: erc20, functionName: "transfer", args: [to, parseEther(amount)] }) }];
    const deadline = (await publicClient.getBlock()).timestamp + 600n;
    const signed = await client.signBatch({ policyId: id, agent: who.account.address, calls, signer: who, deadline });
    const coSignature = approve
      ? (await client.coSignBatch({ message: { policyId: id, agent: who.account.address, calls, nonce: signed.nonce, deadline }, signer: coSigner })).coSignature
      : undefined;
    const args = { policyId: id, calls, deadline, signature: signed.signature, coSignature };
    const sim = await client.simulate({ ...args, agent: who.account.address });
    if (!sim.ok) return sim.error?.errorName ?? "refused";
    const rc = await publicClient.waitForTransactionReceipt({ hash: await client.execute(args) });
    return rc.status === "success" ? "paid" : "reverted";
  };
  const attempts = {
    paid: await pay(policy, bot, treasury, "20"),
    thiefAddress: await pay(policy, bot, bot.account.address, "1"),
    withoutCoSigner: await pay(policy, bot, treasury, "70"),
    withCoSigner: await pay(policy, bot, treasury, "70", true),
    overLimit: await pay(policy, bot, treasury, "50"),
  };
  log(`3. payments     20: ${attempts.paid}; to a thief: ${attempts.thiefAddress}; 70 alone: ${attempts.withoutCoSigner}; 70 co-signed: ${attempts.withCoSigner}; then 50: ${attempts.overLimit}`);

  // ---- 4. a session for an AI agent: 10 tokens, one day
  const manager = new EPKVaultClient({ address: vault, publicClient, walletClient: sessionManager });
  const opened = await manager.openSession({ envelopeId: 1n, signer: agent.account.address, agent: agent.account.address, validUntil: (await publicClient.getBlock()).timestamp + BigInt(DAY) });
  const sessionId = await manager.sessionId(opened);
  await wait(DAY / 2); // the vault's own limit refills meanwhile
  const session = { paid: await pay(sessionId, agent, treasury, "10"), over: await pay(sessionId, agent, treasury, "1") };
  log(`4. AI session   10: ${session.paid}; 1 more: ${session.over}`);

  // ---- 5. the admin key is stolen: the thief schedules a payment address, a guardian sees and stops it
  const thief = new VaultAdmin(vault, publicClient, admin);
  await thief.apply([vaultActions.addDestination(bot.account.address)], "thief");
  const pending = await getPendingOperations(publicClient, vault, createdAt);
  await new EPKEmergency(vault, publicClient, watchtower).cancel(pending[0]!.id);
  const pendingAfter = await getPendingOperations(publicClient, vault, createdAt);
  log(`5. stolen admin "${pending[0]!.label}" scheduled, cancelled by a guardian; still waiting: ${pendingAfter.length}`);

  // ---- 6. upgrade: the owner opts in; address, funds and settings stay
  const newVault = await deploy([], release.bytecode.object);
  await publicClient.waitForTransactionReceipt({ hash: await bank.writeContract({ address: registry, abi: epkRegistryAbi, functionName: "proposeRelease", args: [newVault] }) });
  const upgrader = new EPKUpgrader(vault, publicClient, admin);
  const salt = keccak256(toBytes("upgrade"));
  await publicClient.waitForTransactionReceipt({ hash: (await upgrader.schedule(newVault, salt)).hash });
  await wait(7 * DAY); // both clocks run together: the release window and the vault's own wait
  await publicClient.waitForTransactionReceipt({ hash: await upgrader.execute(newVault, salt) });
  const upgraded = await getVaultHealth(publicClient, vault, createdAt);
  log(`6. upgraded     from ${healthy.version} to ${upgraded.version}; tokens in the vault: ${formatEther(upgraded.assets[0]!.balance)}`);

  // ---- 7. panic: everything stops at once
  await new EPKEmergency(vault, publicClient, guardian).panic();
  const afterPanic = await pay(policy, bot, treasury, "1");
  log(`7. panic        the bot tries to pay: ${afterPanic}`);

  // ---- 8. the admin key is lost: the recovery key appoints a new one, who starts again
  const newAdmin = await newKey();
  const rescue = new EPKEmergency(vault, publicClient, recovery);
  await rescue.recoverAdmin(newAdmin.account.address, salt);
  await wait(2 * DAY);
  await rescue.executeRecovery(newAdmin.account.address, salt);
  const newOwner = new VaultAdmin(vault, publicClient, newAdmin);
  const later = async (actions: Parameters<VaultAdmin["apply"]>[0], tag: string) => {
    const { scheduled } = await newOwner.apply(actions, tag);
    await wait(DAY);
    await newOwner.executeScheduled(scheduled);
  };
  await later([vaultActions.createPolicy(bot.account.address, 0, 0n), vaultActions.unpause()], "restart");
  await later([vaultActions.setAgent(policy + 1n, bot.account.address), vaultActions.setCall(policy + 1n, token, selector("transfer(address,uint256)"))], "restart-2");
  const recovered = { admin: (await getVaultHealth(publicClient, vault)).roles.admin === newAdmin.account.address, paid: await pay(policy + 1n, bot, treasury, "5") };
  log(`8. recovered    new admin in charge: ${recovered.admin}; the bot pays again: ${recovered.paid}`);

  // ---- 9. the last resort: everything to the owner's cold wallet, in one transaction
  let guardianEvacuation = "";
  await new EPKEmergency(vault, publicClient, guardian).evacuate().catch((e) => {
    const data = findRevertData(e);
    guardianEvacuation = data ? explainEpkError(data).split(":")[0]! : String(e);
  });
  await new EPKEmergency(vault, publicClient, evacuator).evacuate();
  const saved = {
    tokens: formatEther(await publicClient.readContract({ address: token, abi: erc20, functionName: "balanceOf", args: [coldWallet] })),
    native: formatEther(await publicClient.getBalance({ address: coldWallet })),
    left: formatEther(await publicClient.readContract({ address: token, abi: erc20, functionName: "balanceOf", args: [vault] })),
  };
  log(`9. evacuated    ${saved.tokens} tokens and ${saved.native} TEST in the cold wallet, ${saved.left} left; a guardian alone: ${guardianEvacuation}`);

  const final = await getVaultHealth(publicClient, vault, createdAt);
  log(`\n${formatVaultHealth(final)}`);
  return { healthy, attempts, session, pending, pendingAfter, upgraded, afterPanic, recovered, saved, guardianEvacuation, final, coldWallet, vault };
}

/** A local chain for one run. */
export async function withAnvil<T>(run: (rpcUrl: string) => Promise<T>): Promise<T> {
  const port = await new Promise<number>((resolve, reject) => {
    const s = createServer().once("error", reject).listen(0, "127.0.0.1", () => {
      const p = (s.address() as { port: number }).port;
      s.close(() => resolve(p));
    });
  });
  const anvil = spawn("anvil", ["--port", String(port), "--silent"], { stdio: "ignore" });
  const failed = new Promise<never>((_, reject) => anvil.once("error", () => reject(new Error("anvil did not start: install Foundry (https://getfoundry.sh)"))));
  const url = `http://127.0.0.1:${port}`;
  const ready = (async () => {
    for (let i = 0; i < 100; i++) {
      if (await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: '{"jsonrpc":"2.0","id":1,"method":"eth_chainId","params":[]}' }).then((r) => r.ok, () => false)) return;
      await new Promise((r) => setTimeout(r, 100));
    }
    throw new Error("anvil did not answer");
  })();
  try {
    await Promise.race([ready, failed]);
    return await run(url);
  } finally {
    anvil.kill();
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  await withAnvil(runLifecycle);
}
