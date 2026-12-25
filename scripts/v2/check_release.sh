#!/usr/bin/env bash
# Read-only checks of the current vault release on a public test network and of the registries it is listed in
# (docs/TESTNET_RELEASE.md). No keys needed; everything is compared with deployments/<network>/epk-release.json.
#   bash scripts/v2/check_release.sh bsc      (BSC Testnet)
#   bash scripts/v2/check_release.sh opbnb    (opBNB Testnet)
# Exit code 0 = everything is as recorded, 1 = something is not (or could not be read). Calls that would send something are
# only simulated (eth_call), and the custom error they revert with is named.
net=$1
case "$net" in
  bsc) R=https://data-seed-prebsc-1-s1.bnbchain.org:8545; F=deployments/bsc-testnet/epk-release.json ;;
  opbnb) R=https://opbnb-testnet-rpc.bnbchain.org; F=deployments/opbnb-testnet/epk-release.json ;;
  *) echo "usage: bash scripts/v2/check_release.sh bsc|opbnb"; exit 1 ;;
esac
j() { python -c "import json; print(json.load(open('$F')).get('$1', ''))" | tr -d '\r'; }
IMPL=$(j implementation); OLD=$(j registry); OLDER=$(j olderRegistry); PLAIN=$(j registryWithoutCouncil); NEW=$(j councilRegistry); C=$(j council); FAC=$(j factory); V=$(j upgradeVault); TOK=$(j token)
STRANGER=0x000000000000000000000000000000000000dEaD
ZERO=0x0000000000000000000000000000000000000000
bad=0
get() { cast call "$@" --rpc-url $R 2>/dev/null | cut -d' ' -f1; }
lower() { printf '%s' "$1" | tr 'A-F' 'a-f'; }
is() { # what, found, wanted
  if [ -n "$2" ] && [ "$(lower "$2")" = "$(lower "$3")" ]; then echo "OK   $1 = $2"; else echo "BAD  $1 = ${2:-(no answer)}, expected $3"; bad=1; fi
}
error_of() { # the name of the custom error a simulated call reverts with
  local out data e
  out=$(cast call "$@" --rpc-url $R 2>&1) && { echo "goes through"; return; }
  data=$(printf '%s' "$out" | grep -o '0x[0-9a-fA-F]\{8,\}' | tail -1)
  for e in "NotCouncil()" "NotPending(address)" "NotAPatch(uint64,uint64)" "UnknownRelease(address)" "CouncilIsOwner(address)"; do
    [ "${data:0:10}" = "$(cast sig "$e")" ] && { echo "$e"; return; }
  done
  echo "unknown: $(printf '%s' "$out" | head -c 160)"
}
echo "== $net, $(date -u +%Y-%m-%dT%H:%M:%SZ), RPC $R"
echo "-- release $IMPL"
is "vaultVersion()" "$(get $IMPL 'vaultVersion()(uint64)')" "$(j version)"
is "code hash" "$(cast code $IMPL --rpc-url $R | cast keccak)" "$(j codehash)"
echo "-- registry for new vaults $NEW"
OWNER=$(get $NEW 'owner()(address)')
[ -n "$OWNER" ] && [ "$(lower $OWNER)" != "$(lower $C)" ] && echo "OK   owner() = $OWNER, not the council" || { echo "BAD  owner() = ${OWNER:-(no answer)}"; bad=1; OWNER=$STRANGER; }
is "council()" "$(get $NEW 'council()(address)')" $C
is "approvalDelay() in seconds" "$(get $NEW 'approvalDelay()(uint256)')" 300
is "isApproved(release)" "$(get $NEW 'isApproved(address)(bool)' $IMPL)" true
is "versionOf(release)" "$(get $NEW 'versionOf(address)(uint64)' $IMPL)" "$(j version)"
# registries of releases up to 2.4.1 take the base from their own list; newer ones are told it
if [ -n "$(get $NEW 'allReleases()(address[])')" ]; then FT="fastTrack(address,address)"; ARGS="$IMPL $IMPL"; else FT="fastTrack(address)"; ARGS="$IMPL"; fi
is "$FT from the owner reverts" "$(error_of --from $OWNER $NEW "$FT" $ARGS)" "NotCouncil()"
is "$FT from a stranger reverts" "$(error_of --from $STRANGER $NEW "$FT" $ARGS)" "NotCouncil()"
is "$FT from the council (already usable: nothing to rush) reverts" "$(error_of --from $C $NEW "$FT" $ARGS)" "NotPending(address)"
is "transferOwnership(council) from the owner reverts" "$(error_of --from $OWNER $NEW 'transferOwnership(address)' $C)" "CouncilIsOwner(address)"
echo "-- public factory $FAC"
is "implementation()" "$(get $FAC 'implementation()(address)')" $IMPL
is "registry()" "$(get $FAC 'registry()(address)')" $NEW
[ -n "$OLD" ] || { echo "BAD  the record names no registry in which the council fast-tracked this release"; bad=1; }
for X in $OLD $OLDER; do
  echo "-- a registry of vaults created before $X: here the council fast-tracked this release"
  is "council()" "$(get $X 'council()(address)')" $C
  is "isApproved(release)" "$(get $X 'isApproved(address)(bool)' $IMPL)" true
  is "versionOf(release)" "$(get $X 'versionOf(address)(uint64)' $IMPL)" "$(j version)"
  is "isUrgent(release)" "$(get $X 'isUrgent(address)(bool)' $IMPL)" true
done
echo "-- the registry of the oldest vaults $PLAIN: the normal path"
is "isApproved(release)" "$(get $PLAIN 'isApproved(address)(bool)' $IMPL)" true
is "versionOf(release)" "$(get $PLAIN 'versionOf(address)(uint64)' $IMPL)" "$(j version)"
is "council() (a registry from before the fast track has none)" "$(get $PLAIN 'council()(address)' || true)$(cast call $PLAIN 'council()(address)' --rpc-url $R 2>&1 | grep -qi 'revert' && echo none)" none
echo "-- upgrade-demo vault $V"
VV=$(get $V 'vaultVersion()(uint64)')
if [ -n "$VV" ] && [ "$VV" -ge "$(j version)" ]; then echo "OK   vaultVersion() = $VV"; else echo "BAD  vaultVersion() = ${VV:-(no answer)}, expected $(j version) or later"; bad=1; fi
[ "$VV" = "$(j version)" ] && is "implementation slot" "0x$(cast storage $V 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc --rpc-url $R | tail -c 41)" $IMPL
is "test tokens in the vault, as before the upgrade" "$(get $TOK 'balanceOf(address)(uint256)' $V)" "$(j upgradeVaultTokensBefore)"
if [ $bad = 0 ]; then echo "RESULT: everything is as recorded"; else echo "RESULT: NOT as recorded, see the BAD lines"; fi
exit $bad
