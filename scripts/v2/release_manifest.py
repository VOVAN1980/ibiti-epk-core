"""The exact code of an EPK release: hashes of the creation code of every contract in the audit scope.

`--write` records the current build in deployments/release-<version>.json (do it on the commit that goes to the
auditor). Without it the build is compared with that record: a single changed byte, a comment included, fails.
scripts/v2/DeployMainnet.s.sol refuses to deploy anything else. Run `forge build` first; no keys, no network.

    python scripts/v2/release_manifest.py            # check (CI)
    python scripts/v2/release_manifest.py --write
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "watchtower"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
from check_storage_layout import source_version  # noqa: E402
from epk_watchtower import keccak  # noqa: E402

CONTRACTS = [  # (name, artifact)
    ("EPKVault", "EPKVault.sol/EPKVault.json"),
    ("EPKVaultEmergency", "EPKVault.sol/EPKVaultEmergency.json"),
    ("EPKRegistry", "EPKRegistry.sol/EPKRegistry.json"),
    ("EPKVaultFactory", "EPKVaultFactory.sol/EPKVaultFactory.json"),
    ("EPKVaultProxy", "EPKVaultFactory.sol/EPKVaultProxy.json"),
    ("DexGuard", "DexGuard.sol/DexGuard.json"),
    ("ThreatFeedGuard", "ThreatFeedGuard.sol/ThreatFeedGuard.json"),
    ("CompositeGuard", "CompositeGuard.sol/CompositeGuard.json"),
]
EIP170 = 24_576


def build():
    out = {"version": source_version(), "compiler": None, "creationCodeHash": {}, "runtimeBytes": {}}
    for name, path in CONTRACTS:
        a = json.load(open(f"out/{path}", encoding="utf-8"))
        s = a["metadata"]["settings"]
        out["compiler"] = {"solc": a["metadata"]["compiler"]["version"], "evmVersion": s["evmVersion"], "viaIR": s.get("viaIR"),
                           "optimizerRuns": s["optimizer"]["runs"]}
        out["creationCodeHash"][name] = "0x" + keccak(bytes.fromhex(a["bytecode"]["object"][2:])).hex()
        size = len(a["deployedBytecode"]["object"]) // 2 - 1
        out["runtimeBytes"][name] = size
        if size > EIP170:
            sys.exit(f"BAD {name}: {size} bytes, over the EIP-170 limit of {EIP170}")
    return out


def main():
    now = build()
    target = f"deployments/release-{now['version']}.json"
    if "--write" in sys.argv:
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            json.dump(now, f, indent=2)
            f.write("\n")
        print(f"wrote {target}")
        return
    if not os.path.exists(target):
        sys.exit(f"BAD no record of this release: {target} (create it with --write)")
    recorded, ok = json.load(open(target, encoding="utf-8")), True
    for name, _ in CONTRACTS:
        same = recorded["creationCodeHash"].get(name) == now["creationCodeHash"][name]
        ok &= same
        print(f"{'OK ' if same else 'BAD'} {name}: {now['runtimeBytes'][name]} bytes, "
              f"{'the recorded code' if same else 'NOT the recorded code'} ({now['creationCodeHash'][name][:18]}…)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
