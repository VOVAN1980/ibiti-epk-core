"""Compare the contracts of a test-network release with this repository's build, byte for byte.

Reads deployments/<network>/epk-release.json (scripts/v2/ReleaseTestnet.s.sol) and checks the release, its
emergency module, the registry with a security council and the public factory against `out/` (run
`forge build` first). The values a constructor writes into the code (immutables) differ from the build by nature: they are
compared with what the record says they must be. No keys needed.

    python scripts/v2/check_release_build.py bsc
    python scripts/v2/check_release_build.py opbnb
"""

import json
import sys
import urllib.request

NETWORKS = {
    "bsc": ("deployments/bsc-testnet/epk-release.json", "https://data-seed-prebsc-1-s1.bnbchain.org:8545"),
    "opbnb": ("deployments/opbnb-testnet/epk-release.json", "https://opbnb-testnet-rpc.bnbchain.org"),
}
# name in the record, label, artifact, and what its immutables must be (names in the record, or a number)
CONTRACTS = [
    ("implementation", "EPKVault release", "out/EPKVault.sol/EPKVault.json", ("implementation", "emergencyModule")),
    ("emergencyModule", "its emergency module", "out/EPKVault.sol/EPKVaultEmergency.json", ()),
    ("councilRegistry", "registry with a security council", "out/EPKRegistry.sol/EPKRegistry.json", ("council", "version")),
    ("factory", "public factory", "out/EPKVaultFactory.sol/EPKVaultFactory.json", ("implementation", "councilRegistry")),
]
PROXIABLE_UUID = "0x52d1902d"  # an implementation answers it only if it knows its own address


def rpc_call(rpc, method, *params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    req = urllib.request.Request(rpc, body, {"Content-Type": "application/json", "User-Agent": "epk-check"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("result")


def compare(artifact, code):
    """(does the code equal the build, apart from the immutables?, [value of each immutable, None if its places disagree])"""
    art = json.load(open(artifact, encoding="utf-8"))["deployedBytecode"]
    local, onchain, values = bytearray.fromhex(art["object"][2:]), bytearray.fromhex(code[2:]), []
    for refs in art.get("immutableReferences", {}).values():
        found = set()
        for ref in refs:
            a, b = ref["start"], ref["start"] + ref["length"]
            found.add(int.from_bytes(onchain[a:b], "big"))
            for buf in (local, onchain):
                buf[a:b] = bytes(b - a)
        values.append(found.pop() if len(found) == 1 else None)
    return len(onchain) > 0 and local == onchain, values


def as_number(x):
    return int(x, 16) if isinstance(x, str) else x


def main():
    net = sys.argv[1] if len(sys.argv) > 1 else "bsc"
    record, rpc = NETWORKS[net]
    rel = json.load(open(record, encoding="utf-8"))
    ok = True
    for key, label, artifact, wanted in CONTRACTS:
        address = rel[key]
        code = rpc_call(rpc, "eth_getCode", address, "latest")
        if not code:
            sys.exit(f"BAD {label} {address}: the node gave no answer, nothing was compared")
        same, values = compare(artifact, code)
        ok &= same
        print(f"{'OK ' if same else 'BAD'} {label} {address}: {len(code) // 2 - 1} bytes, "
              f"{'equals' if same else 'DIFFERS from'} {artifact}, apart from its immutables")
        if not wanted:
            continue
        if key == "councilRegistry" and len(values) == 1:
            wanted = ("council",)  # registries up to release 2.4.1 do not keep their first version in the code
        right = None not in values and sorted(values) == sorted(as_number(rel[w]) for w in wanted)
        if key == "implementation":  # which of the two is its own address? (the other one is what it delegates to)
            right = right and bool(rpc_call(rpc, "eth_call", {"to": address, "data": PROXIABLE_UUID}, "latest"))
        ok &= right
        print(f"{'OK ' if right else 'BAD'}   its immutables {'are' if right else 'are NOT'} the recorded " + " and ".join(wanted)
              + ("" if right else ": " + ", ".join("?" if v is None else hex(v) for v in values)))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
