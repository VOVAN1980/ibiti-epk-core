# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
"""Write deployments/<network>/epk-guards-evidence.json — the machine-readable claims of the guard demo on the
current EPKVault release — from the deployment / run files and the mined receipts.

    python scripts/v2/build_guards_evidence.py                           # BSC Testnet
    python scripts/v2/build_guards_evidence.py --network opbnb-testnet   # opBNB Testnet

Every claim is then re-checked against the chain by:
    python scripts/v2/verify_evidence.py --evidence deployments/bsc-testnet/epk-guards-evidence.json --doc docs/TESTNET_GUARDS.md
    python scripts/v2/verify_evidence.py --network opbnb-testnet --evidence deployments/opbnb-testnet/epk-guards-evidence.json --doc docs/TESTNET_OPBNB_GUARDS.md

Amounts are read from the
receipts (exact, 18 decimals); the expected revert reason of every attack is the one the vault returned
when it was sent, and the verifier proves it from the execution trace (STRICT) or a replay.
"""
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal

sys.path.insert(0, "scripts/v2")
import verify_evidence as ve  # noqa: E402  (pure Python, no packages)
from verify_evidence import Chain, keccak, selector, topic0  # noqa: E402

KEY = sys.argv[sys.argv.index("--network") + 1] if "--network" in sys.argv else "bsc-testnet"
ve.use_network(KEY)
NET = ve.NETWORK
D = f"deployments/{KEY}"
OUT = f"{D}/epk-guards-evidence.json"
NATIVE = "0x" + "00" * 20
chain = Chain(ve.NODES)
OPBNB = NET["chainId"] == 5611
BSC_PANCAKE_FACTORY = "0x6725F303b657a9451d8BA641348b6761A6CC7a17"


def amount(word_hex):
    """exact decimal string of an 18-decimals amount"""
    v = Decimal(int(word_hex, 16)) / Decimal(10 ** 18)
    s = format(v, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def pad(addr):
    return "0x" + addr.lower()[2:].rjust(64, "0")


def stale_day():
    """the day the opBNB Binance Oracle feed last updated, as recorded in the attack results"""
    dep = json.load(open(f"{D}/epk-guards.json"))
    r = chain.call(dep["oracleFeed"], selector("latestRoundData()"))
    return datetime.fromtimestamp(int(r[194:258], 16), timezone.utc).strftime("%Y-%m-%d")


def load_broadcast(path):
    """A Foundry broadcast record's transactions, each with the hash that was really mined for it.

    Foundry can store the hashes of a run in the wrong order (seen on BSC Testnet on 2026-12-10), so every
    transaction is matched again with a receipt of the same run by sender and nonce."""
    rec = json.load(open(path))
    mined = {}
    for r in rec.get("receipts", []):
        t = chain("eth_getTransactionByHash", r["transactionHash"])
        mined[(t["from"].lower(), int(t["nonce"], 16))] = (r["transactionHash"], t)
    txs = rec["transactions"]
    for t in txs:
        key = (t["transaction"]["from"].lower(), int(t["transaction"]["nonce"], 16))
        assert key in mined, f"{path}: no mined transaction from {key[0]} with nonce {key[1]}"
        h, m = mined[key]
        want = t["transaction"]
        same = ((want.get("input") or "0x").lower() == (m["input"] or "0x").lower()
                and int(want.get("value") or "0x0", 16) == int(m["value"], 16)
                and (want.get("to") or "").lower() == (m["to"] or "").lower())
        assert same, f"{path}: nonce {key[1]} was mined as a different call (target, value or input)"
        t["hash"] = h
    return txs


def att_last():
    return "A14" if OPBNB else "A13"


def main():
    dep = json.load(open(f"{D}/epk-guards.json"))
    ver = f"{dep['version'] // 10000}.{dep['version'] // 100 % 100}.{dep['version'] % 100}"
    delay = f"{dep['delay'] // 60}-minute" if dep["delay"] < 3600 else f"{dep['delay'] // 3600}-hour"
    run = json.load(open(f"{D}/epk-guards-run.json"))
    cid = NET["chainId"]
    deploy_txs = load_broadcast(f"broadcast/DeployGuardDemo.s.sol/{cid}/run-latest.json")
    allowed_txs = load_broadcast(f"broadcast/RunGuardDemo.s.sol/{cid}/allowed-latest.json")
    control_path = f"broadcast/RunGuardDemo.s.sol/{cid}/control-latest.json"
    # the plain-wallet control trade is only run when the real WBNB/BUSD pool is mispriced (BSC Testnet)
    control_tx = None if OPBNB or not os.path.exists(control_path) else load_broadcast(control_path)[0]
    block_tx = load_broadcast(f"broadcast/RunGuardDemo.s.sol/{cid}/blockSupplier-latest.json")[0]
    attacks = json.load(open(f"{D}/epk-guards-attacks-results.json"))["results"] + \
        json.load(open(f"{D}/epk-guards-blocked-results.json"))["results"]

    pancake_factory = dep.get("pancakeFactory", BSC_PANCAKE_FACTORY)
    net = NET["name"]
    price_word = "test BNB price" if OPBNB else "Chainlink price"

    def pair(a, b):
        r = chain.call(pancake_factory, selector("getPair(address,address)") + pad(a)[2:] + pad(b)[2:])
        return "0x" + r[-40:]

    tusd_pool = pair(dep["wbnb"], dep["tusd"])
    busd_pool = None if OPBNB else pair(dep["wbnb"], dep["busd"])

    contracts_spec = [
        ("implementation", dep["implementation"], f"EPKVault {ver} implementation (the current public release)", "out/EPKVault.sol/EPKVault.json"),
        ("registry", dep["registry"], "EPKRegistry of the public stack (5-minute test-network release window)", None),
        ("factory", dep["factory"], f"EPKVaultFactory for {ver} — the SDK's public factory", "out/EPKVaultFactory.sol/EPKVaultFactory.json"),
        ("vault", dep["vault"], f"EPKVault {ver} guard demo vault (proxy)", "out/EPKVaultFactory.sol/EPKVaultProxy.json"),
        ("dexGuard", dep["dexGuard"], "DexGuard (with the 2026-11-08 fixes)", "out/DexGuard.sol/DexGuard.json"),
        ("threatFeed", dep["threatFeed"], "ThreatFeed V2 (ThreatFeedGuard)", "out/ThreatFeedGuard.sol/ThreatFeedGuard.json"),
        ("compositeGuard", dep["compositeGuard"], "CompositeGuard (ThreatFeed V2 + DexGuard)", "out/CompositeGuard.sol/CompositeGuard.json"),
    ]
    if OPBNB:
        usd = int(dep["bnbUsdAnswer"]) / 1e8
        contracts_spec += [
            ("oracleGuard", dep["oracleGuard"], "DexGuard on the official opBNB oracle (Binance Oracle BNB / USD), same rules",
             "out/DexGuard.sol/DexGuard.json"),
            ("token", dep["tusd"], "tUSD — the guard demo's test stablecoin (only the demo admin can mint)",
             "out/EPKTestUSD.sol/EPKTestUSD.v2-size.json"),
            ("tusdFeed", dep["tusdFeed"], "fixed $1 test feed for tUSD", "out/EPKFixedPriceFeed.sol/EPKFixedPriceFeed.v2-size.json"),
            ("bnbUsdFeed", dep["bnbUsdFeed"],
             f"fixed BNB / USD test price, ${usd:,.2f}: copied from Chainlink BNB / USD on BSC Testnet (opBNB has no Chainlink feeds)",
             "out/EPKFixedPriceFeed.sol/EPKFixedPriceFeed.v2-size.json"),
            ("router", dep["router"], "PancakeSwap V2 router (opBNB Testnet, not ours)", None),
            ("tusdPool", tusd_pool, "PancakeSwap tUSD/WBNB pool, created by the demo admin at the test BNB price", None),
            ("oracleFeed", dep["oracleFeed"], "Binance Oracle BNB / USD feed adapter (opBNB Testnet, not ours)", None),
        ]
    else:
        contracts_spec += [
            ("token", dep["tusd"], "tUSD — the guard demo's test stablecoin", None),
            ("tusdFeed", dep["tusdFeed"], "fixed $1 test feed for tUSD", None),
            ("router", dep["router"], "PancakeSwap V2 router (BSC Testnet, not ours)", None),
            ("tusdPool", tusd_pool, "PancakeSwap tUSD/WBNB pool, kept at the Chainlink price by the demo admin", None),
            ("busd", dep["busd"], "BUSD (BSC Testnet, not ours)", None),
            ("busdPool", busd_pool, "PancakeSwap WBNB/BUSD pool (BSC Testnet, not ours)", None),
            ("bnbUsdFeed", dep["bnbUsdFeed"], "Chainlink BNB / USD (BSC Testnet)", None),
            ("busdUsdFeed", dep["busdUsdFeed"], "Chainlink BUSD / USD (BSC Testnet)", None),
        ]
    contracts = {}
    for key, addr, label, artifact in contracts_spec:
        code = chain("eth_getCode", addr, "latest")
        c = {"address": addr, "label": label, "codeHash": "0x" + keccak(bytes.fromhex(code[2:])).hex()}
        if artifact:
            c["artifact"] = artifact
        contracts[key] = c
    contracts["implementation"].update({"pinnedInRegistry": True, "vaultVersion": dep["version"]})
    contracts["vault"].update({"proxyImplementation": "implementation", "createdAtBlock": dep["createdAtBlock"]})
    if OPBNB:
        contracts["tusdFeed"]["fixedPrice"] = {"answer": 10 ** 8}
        contracts["bnbUsdFeed"]["fixedPrice"] = {
            "answer": int(dep["bnbUsdAnswer"]),
            "source": {"chainId": int(dep["bnbUsdSourceChainId"]), "feed": dep["bnbUsdSource"],
                       "round": str(dep["bnbUsdSourceRound"]), "label": "Chainlink BNB / USD"}}  # a string: too big for JSON readers

    roles = {k: dep[k] for k in ("admin", "guardian1", "guardian2", "recovery", "sessionManager", "operator", "agent",
                                 "responder", "supplier", "attacker")}
    sessions = {"guarded": run["sessionGuarded"], "unguarded": run["sessionUnguarded"]}
    TRANSFER = "Transfer(address,address,uint256)"

    def receipt(h):
        return chain("eth_getTransactionReceipt", h)

    def log_data(rc, emitter, event, topics):
        for lg in rc["logs"]:
            if lg["address"].lower() == emitter.lower() and lg["topics"][0] == topic0(event) and \
                    all(lg["topics"][i + 1] == pad(t) for i, t in enumerate(topics)):
                return lg["data"][2:]
        raise RuntimeError(f"{event} not found in {rc['transactionHash']}")

    def words(data, n):
        return [amount(data[64 * i:64 * i + 64]) for i in range(n)]

    def by_selector(txs, sig):
        sel = selector(sig)
        return [t for t in txs if t["transaction"]["input"].startswith(sel)]

    txs = []

    def add(step, what, h, frm, to, events=None, expect="success", error=None):
        t = {"step": step, "what": what, "tx": h, "from": frm, "to": to, "expect": expect}
        if events:
            t["events"] = events
        if error:
            t["error"] = error
        txs.append(t)

    def alignment(t, step, when):
        rc = receipt(t["hash"])
        sold = words(log_data(rc, dep["tusd"], TRANSFER, [dep["admin"], tusd_pool]), 1)
        add(step, f"{when}: admin puts the demo pool at the {price_word} (sells {sold[0]} freshly minted tUSD into it)",
            t["hash"], "admin", "router", [{"emitter": "token", "event": TRANSFER, "indexed": ["admin", "tusdPool"], "data": sold}])

    # ---- setup (selected transactions) ------------------------------------------------------------
    swap_t4e = "swapExactTokensForETH(uint256,uint256,address[],address,uint256)"
    for t in by_selector(deploy_txs, swap_t4e):
        alignment(t, "D1", "setup")
    for t in by_selector(deploy_txs, "addLiquidityETH(address,uint256,uint256,uint256,address,uint256)"):
        rc = receipt(t["hash"])
        seeded = words(log_data(rc, dep["tusd"], TRANSFER, [dep["admin"], tusd_pool]), 1)
        bnb = amount(format(int(dep["poolBnb"]), "x"))
        add("D1", f"admin creates a tUSD/WBNB pool on PancakeSwap at the test BNB price ({bnb} BNB + {seeded[0]} tUSD)",
            t["hash"], "admin", "router",
            [{"emitter": "token", "event": TRANSFER, "indexed": ["admin", "tusdPool"], "data": seeded}])
    h = by_selector(deploy_txs, "createVault(address[],uint256,address,bytes32)")[0]["hash"]
    add("D2", f"admin creates a new EPKVault {ver} through the PUBLIC {ver} factory (5-minute test-network upgrade clocks)",
        h, "admin", "factory",
        [{"emitter": "factory", "event": "VaultCreated(address,address,uint256,address)", "indexed": ["vault", "admin"]}])
    h = by_selector(deploy_txs, "createPolicy(address,uint48,uint128,address)")[0]["hash"]
    add("D3", "trading policy for the operator key, guarded by ThreatFeed V2 + DexGuard", h, "admin", "vault",
        [{"emitter": "vault", "event": "PolicyUpdated(uint256,address,uint48,uint128,address)", "indexed": ["uint:0", "operator"]}])
    if OPBNB:
        h = by_selector(deploy_txs, "createPolicy(address,uint48,uint128,address)")[1]["hash"]
        add("D3b", "a second trading policy for the operator key, guarded by the same DEX rules priced by the official opBNB "
            "oracle (Binance Oracle BNB / USD)", h, "admin", "vault",
            [{"emitter": "vault", "event": "PolicyUpdated(uint256,address,uint48,uint128,address)",
              "indexed": [f"uint:{int(dep['oraclePolicy'])}", "operator"]}])
    h = by_selector(deploy_txs, "setEnvelopeGuard(uint256,address)")[0]["hash"]
    add("D4", "agent-session envelope 1 gets the same guard (envelope 2 stays unguarded on purpose)", h, "admin", "vault",
        [{"emitter": "vault", "event": "EnvelopeGuardSet(uint256,address)", "indexed": ["uint:1", "compositeGuard"]}])
    h = by_selector(deploy_txs, "finalizeSetup()")[0]["hash"]
    add("D5", f"setup finished: from now on every loosening needs the {delay} timelock", h, "admin", "vault",
        [{"emitter": "vault", "event": "SetupFinalized()"}])

    # ---- allowed trades -----------------------------------------------------------------------------
    for t in by_selector(allowed_txs, swap_t4e):
        alignment(t, "P1", "before trading")
    ex = by_selector(allowed_txs, "execute(uint256,(address,uint256,bytes)[],uint256,bytes,bytes)")
    op = by_selector(allowed_txs, "openSession(uint256,address,address,uint48)")
    rc = receipt(ex[0]["hash"])
    got = words(log_data(rc, dep["tusd"], TRANSFER, [tusd_pool, dep["vault"]]), 1)
    out = words(log_data(rc, dep["vault"], "Outflow(address,uint256,uint256)", [NATIVE]), 2)
    add("S1", "operator: vault swaps 0.0001 BNB for tUSD on PancakeSwap — at a fair price, output to the vault",
        ex[0]["hash"], "operator", "vault",
        [{"emitter": "vault", "event": "Executed(uint256,address,address,uint256,uint256)", "indexed": ["uint:0", "operator", "operator"]},
         {"emitter": "vault", "event": "Outflow(address,uint256,uint256)", "indexed": [NATIVE], "data": out, "unit": "BNB"},
         {"emitter": "token", "event": TRANSFER, "indexed": ["tusdPool", "vault"], "data": got}])
    rc = receipt(ex[1]["hash"])
    sold = words(log_data(rc, dep["tusd"], TRANSFER, [dep["vault"], tusd_pool]), 1)
    add("S2", "operator: vault sells 0.05 tUSD for BNB (approve, swap, allowance reset)", ex[1]["hash"], "operator", "vault",
        [{"emitter": "vault", "event": "Executed(uint256,address,address,uint256,uint256)", "indexed": ["uint:0", "operator", "operator"]},
         {"emitter": "token", "event": TRANSFER, "indexed": ["vault", "tusdPool"], "data": sold}])
    add("S3", "operator: vault pays the supplier 1 tUSD (plain payments pass the guards)", ex[2]["hash"], "operator", "vault",
        [{"emitter": "token", "event": TRANSFER, "indexed": ["vault", "supplier"], "data": ["1"]}])
    add("S4", "session manager opens an AI-agent session in the GUARDED envelope 1", op[0]["hash"], "sessionManager", "vault",
        [{"emitter": "vault", "event": "SessionOpened(uint256,uint256,address,address,uint48)",
          "indexed": ["session:guarded", "uint:1", "agent"]}])
    add("S5", "session manager opens an AI-agent session in the UNGUARDED envelope 2", op[1]["hash"], "sessionManager", "vault",
        [{"emitter": "vault", "event": "SessionOpened(uint256,uint256,address,address,uint48)",
          "indexed": ["session:unguarded", "uint:2", "agent"]}])
    rc = receipt(ex[3]["hash"])
    got = words(log_data(rc, dep["tusd"], TRANSFER, [tusd_pool, dep["vault"]]), 1)
    add("S6", "AI agent, on its own, swaps 0.0001 BNB for tUSD inside the guarded session", ex[3]["hash"], "agent", "vault",
        [{"emitter": "vault", "event": "Executed(uint256,address,address,uint256,uint256)",
          "indexed": ["session:guarded", "agent", "agent"]},
         {"emitter": "token", "event": TRANSFER, "indexed": ["tusdPool", "vault"], "data": got}])

    # ---- attacks (all rejected on-chain) ---------------------------------------------------------------
    words_for = {
        "a_recipientAttacker": ("A1", "operator key signs a swap whose output goes to the attacker"),
        "b_minOutOne": ("A2", "operator key signs a swap that accepts any price (minimum out = 1)"),
        "c_mispricedRealPool": ("A3", "operator key signs a swap on the REAL WBNB/BUSD pool at that pool's own quote (~37 % below Chainlink)"),
        "d_feeOnTransferFunction": ("A4", "operator key uses an unsupported router function (fee-on-transfer variant)"),
        "e_farDeadline": ("A5", "operator key signs a swap valid for 2 days (to run later at a worse price)"),
        "f_approveNonRouter": ("A6", "operator key approves a non-router (the supplier) to pull tUSD"),
        "g_unlistedToken": ("A7", "operator key swaps into a token that is not on the guard's list ("
                                  + ("PancakeSwap's MOCK Token A" if OPBNB else "CAKE") + ")"),
        "h_sessionToAttacker": ("A8", "AI agent (guarded session) sends a swap's output to the attacker"),
        "i_unguardedSessionSwap": ("A9", "AI agent uses the UNGUARDED session to call the router — the other path"),
        "j_removeGuardWithoutTimelock": ("A10", "admin key tries to remove the session guard without the timelock"),
        "l_transferToRouter": ("A11", "operator key parks 1 tUSD at the router, where anyone could sweep it"),
        "k_payBlockedSupplier": ("A13", "after the block: operator key tries to pay the supplier again"),
    }
    if OPBNB:
        words_for["m_frozenOracle"] = ("A14", "operator key, second policy: a fair swap priced by the official opBNB oracle "
                                              f"(Binance Oracle BNB / USD), whose feed last updated on {stale_day()}")
    sender = {"operator": "operator", "guardAgent": "agent", "guardAdmin": "admin"}
    for r in attacks:
        step, what = words_for[r["attack"]]
        if r["attack"] == "c_mispricedRealPool" and r["status"] == "SUCCEEDED":
            # the real pool is not always mispriced: at a fair (or better) quote the guard rightly lets the trade through
            rc = receipt(r["tx"])
            got_busd = words(log_data(rc, dep["busd"], TRANSFER, [busd_pool, dep["vault"]]), 1)
            # how the pool's quote compared with Chainlink in that block (the guard allows at most 1 % below)
            blk = rc["blockNumber"]
            bnb_usd = int(chain.call(dep["bnbUsdFeed"], selector("latestRoundData()"), blk)[66:130], 16)
            busd_usd = int(chain.call(dep["busdUsdFeed"], selector("latestRoundData()"), blk)[66:130], 16)
            sold = words(log_data(rc, dep["vault"], "Outflow(address,uint256,uint256)", [NATIVE]), 2)[0]
            diff = Decimal(got_busd[0]) * busd_usd / (Decimal(sold) * bnb_usd) * 100 - 100
            assert diff >= -1, f"A3 went through {diff:.2f} % below Chainlink — check the guard"
            vs = f"{abs(diff):.1f} % {'more' if diff >= 0 else 'less'} than" if abs(diff) >= Decimal("0.05") else "the same as"
            add(step, "operator key signs a swap on the REAL WBNB/BUSD pool at that pool's own quote — in that block the pool "
                f"paid {vs} the Chainlink price (the guard refuses only a price more than 1 % below it), so it is a fair "
                "trade and the guard lets it through (a bad price is refused in A2)", r["tx"], sender[r["from"]], "vault",
                [{"emitter": "vault", "event": "Executed(uint256,address,address,uint256,uint256)", "indexed": ["uint:0", "operator", "operator"]},
                 {"emitter": "busd", "event": TRANSFER, "indexed": ["busdPool", "vault"], "data": got_busd, "unit": "BUSD"}])
            continue
        add(step, what, r["tx"], sender[r["from"]], "vault", expect="reverted", error=r["error"])

    # ---- the plain-wallet control trade and the threat-feed block --------------------------------------
    if control_tx:
        rc = receipt(control_tx["hash"])
        got_busd = words(log_data(rc, dep["busd"], TRANSFER, [busd_pool, dep["operator"]]), 1)
        add("C1", "control: a PLAIN wallet (no EPK) makes the same 0.0001 BNB -> BUSD trade on the real pool", control_tx["hash"],
            "operator", "router", [{"emitter": "busd", "event": TRANSFER, "indexed": ["busdPool", "operator"], "data": got_busd, "unit": "BUSD"}])
    add("A12", "ThreatFeed V2: a responder blocks the supplier (reported as a drainer) — instantly", block_tx["hash"],
        "responder", "threatFeed",
        [{"emitter": "threatFeed", "event": "Blocked(address,address,bytes32)", "indexed": ["supplier", "responder"]}])

    def block_of(t):
        return int(receipt(t["tx"])["blockNumber"], 16)

    for t in txs:
        t["_block"] = block_of(t)
    txs.sort(key=lambda t: (t["_block"], t["step"]))
    att = [t for t in txs if t["expect"] == "reverted"]
    window = {"label": f"attacks A1-{att_last()} (no tUSD may leave the vault)", "fromBlock": att[0]["_block"] - 1,
              "toBlock": att[-1]["_block"]}
    for t in txs:
        del t["_block"]

    prices = ("a fixed BNB / USD test price copied from Chainlink on BSC Testnet (opBNB has no Chainlink feeds), and a "
              "second DexGuard on the official opBNB oracle (Binance Oracle)") if OPBNB else "real Chainlink feeds"
    doc_name = "docs/TESTNET_OPBNB_GUARDS.md" if OPBNB else "docs/TESTNET_GUARDS.md"
    net_opt = f" --network {KEY}" if OPBNB else ""
    ev = {
        "about": f"Machine-readable claims of the guard demo on EPKVault {ver} on {net}: a vault created through the "
                 f"public {ver} factory (5-minute test-network upgrade clocks), with DexGuard, ThreatFeed V2 and CompositeGuard on the "
                 f"real PancakeSwap V2 testnet router and {prices}. scripts/v2/verify_evidence.py{net_opt} --evidence <this "
                 f"file> --doc {doc_name} checks every claim. Amounts have 18 decimals. Testnet only; not audited.",
        "chainId": cid,
        "tokenSymbol": "tUSD",
        "contracts": contracts,
        "roles": roles,
        "sessions": sessions,
        "transactions": txs,
        "checkpoints": [],
        "attackWindows": [window],
    }
    json.dump(ev, open(OUT, "w", encoding="utf-8", newline="\n"), indent=1)
    print(f"wrote {OUT}: {len(contracts)} contracts, {len(txs)} transactions "
          f"({len(att)} rejected), attack window {window['fromBlock']}..{window['toBlock']}")


if __name__ == "__main__":
    main()
