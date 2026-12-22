"""Compare a Slither run with the findings explained in docs/SLITHER_TRIAGE.md.

A green scanner job must mean "the scanner ran and found nothing new". This fails when the report is missing or
says the run failed, when there is a finding nobody has explained yet, and when an explained one has gone (then
the list is out of date). Line numbers are not part of the comparison, so moving code does not matter.

    slither . --foundry-out-directory out --exclude-dependencies --filter-paths "test/|lib/|scripts/" --json reports/slither.json
    python scripts/v2/check_slither.py reports/slither.json
    python scripts/v2/check_slither.py reports/slither.json --write    # after explaining every finding in the triage
"""

import collections
import json
import sys

BASELINE = "docs/slither-baseline.json"


def where(element):
    """Contract.function(...) or Contract.variable; a line or a parameter is named by its function."""
    names, e = [], element
    while e:
        fields = e.get("type_specific_fields", {})
        if e["type"] != "node":  # a line of code: its text and number change too easily
            names.append(fields.get("signature") or e["name"])
        e = fields.get("parent")
        if e and e["type"] not in ("contract", "function"):
            break
    return ".".join(reversed(names))


def findings(report):
    out = collections.Counter()
    for d in report["results"].get("detectors", []):
        out[f"{d['impact']} | {d['check']} | {where(d['elements'][0]) if d['elements'] else '-'}"] += 1
    return out


def main():
    try:
        report = json.load(open(sys.argv[1], encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"BAD no usable Slither report: {type(e).__name__}. The scanner did not run.")
    if not report.get("success"):
        sys.exit(f"BAD Slither failed: {str(report.get('error'))[:500]}")
    now = findings(report)
    if "--write" in sys.argv:
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as f:
            json.dump(dict(sorted(now.items())), f, indent=1)
            f.write("\n")
        print(f"wrote {BASELINE}: {sum(now.values())} findings")
        return
    known = collections.Counter(json.load(open(BASELINE, encoding="utf-8")))
    new, gone = now - known, known - now
    for k, n in new.items():
        print(f"NEW  x{n} {k}")
    for k, n in gone.items():
        print(f"GONE x{n} {k}")
    print(f"{sum(now.values())} findings, {sum(new.values())} new, {sum(gone.values())} no longer reported")
    sys.exit(1 if new or gone else 0)


if __name__ == "__main__":
    main()
