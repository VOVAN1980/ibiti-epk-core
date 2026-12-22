"""Storage layout of every EPKVault release: snapshots and an automatic append-only check.

A vault keeps its storage when its owner opts into a newer release, so every release must leave each older
variable where it is (same slot, offset, size and type, struct fields included) and only append new ones.
This compares the current build with every snapshot in docs/storage-layout/, and the vault with its emergency
module, which runs on the vault's storage (delegatecall). Run `forge build` first; no keys, no network.

    python scripts/v2/check_storage_layout.py            # check (CI)
    python scripts/v2/check_storage_layout.py --write    # save the snapshot of the current version
    python scripts/v2/check_storage_layout.py --write --out <forge out folder> --version 2.3.0
"""

import glob
import json
import os
import re
import sys

SNAPSHOTS = "docs/storage-layout"
SOURCE = "contracts/v2/EPKVault.sol"


def clean(type_label):
    """`struct EPKVaultLayout.Envelope` and `struct EPKVault.Envelope` are the same type."""
    return re.sub(r"(struct|enum|contract) (?:\w+\.)?(\w+)", r"\1 \2", type_label)


def from_artifact(path):
    layout = json.load(open(path, encoding="utf-8"))["storageLayout"]
    types = layout["types"] or {}

    def row(v):
        t = types[v["type"]]
        return {"name": v["label"], "type": clean(t["label"]), "slot": int(v["slot"]), "offset": v["offset"],
                "bytes": int(t["numberOfBytes"])}

    structs = {clean(t["label"]): [row(m) for m in t["members"]] for t in types.values() if t.get("members")}
    return {"variables": [row(v) for v in layout["storage"]], "structs": dict(sorted(structs.items()))}


def from_table(path):
    """Snapshots before 2.3.0 are `forge inspect` tables (variables only, no struct fields)."""
    rows = []
    for line in open(path, encoding="utf-8"):
        c = [x.strip() for x in line.split("|")]
        if len(c) >= 7 and c[3].isdigit():
            rows.append({"name": c[1], "type": clean(c[2]), "slot": int(c[3]), "offset": int(c[4]), "bytes": int(c[5])})
    return {"variables": rows, "structs": {}}


def compare(old, new):
    """Problems that would corrupt a vault moving from layout `old` to layout `new` (empty = safe)."""
    problems = []
    if not old["variables"]:
        problems.append("the snapshot is empty")
    for i, v in enumerate(old["variables"]):
        now = new["variables"][i] if i < len(new["variables"]) else None
        if now != v:
            problems.append(f"variable {i} was {v}, now {now}")
    end = max((v["slot"] * 32 + v["offset"] + v["bytes"] for v in old["variables"]), default=0)
    for v in new["variables"][len(old["variables"]):]:
        if v["slot"] * 32 + v["offset"] < end:
            problems.append(f"new variable {v} overlaps older storage")
    for name, fields in old["structs"].items():
        now = new["structs"].get(name)
        if now is None or now[:len(fields)] != fields:
            problems.append(f"{name} was {fields}, now {now}")
    return problems


def version_key(path):
    return tuple(int(x) for x in re.search(r"-(\d+)\.(\d+)\.(\d+)\.", os.path.basename(path)).groups())


def source_version():
    n = int(re.search(r"return (\d+_\d+); // \d", open(SOURCE, encoding="utf-8").read()).group(1).replace("_", ""))
    return f"{n // 10000}.{n // 100 % 100}.{n % 100}"


def option(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    out = option("--out", "out")
    version = option("--version", None) or source_version()
    vault = from_artifact(f"{out}/EPKVault.sol/EPKVault.json")
    module = from_artifact(f"{out}/EPKVault.sol/EPKVaultEmergency.json")
    target = f"{SNAPSHOTS}/EPKVault-{version}.json"
    if "--write" in sys.argv:
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            json.dump(vault, f, indent=1)
            f.write("\n")
        print(f"wrote {target}: {len(vault['variables'])} variables, {len(vault['structs'])} structs")
        return
    ok = vault == module
    print(f"{'OK ' if ok else 'BAD'} the emergency module has the vault's layout")
    if not os.path.exists(target):
        ok = False
        print(f"BAD no snapshot of the current version: {target} (create it with --write)")
    elif json.load(open(target, encoding="utf-8")) != vault:
        ok = False
        print(f"BAD {target} is not the layout of this build")
    for path in sorted(glob.glob(f"{SNAPSHOTS}/EPKVault-*.*"), key=version_key):
        old = json.load(open(path, encoding="utf-8")) if path.endswith(".json") else from_table(path)
        problems = compare(old, vault)
        ok &= not problems
        print(f"{'BAD' if problems else 'OK '} {os.path.basename(path)} -> {version}: "
              f"{len(old['variables'])} variables kept" + "".join(f"\n      {p}" for p in problems))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
