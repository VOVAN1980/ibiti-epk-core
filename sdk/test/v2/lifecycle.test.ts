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
