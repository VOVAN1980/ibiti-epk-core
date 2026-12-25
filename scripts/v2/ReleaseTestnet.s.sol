// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Script.sol";
import "forge-std/console2.sol";

import {EPKVault} from "../../contracts/v2/EPKVault.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {EPKDemoToken} from "./demo/EPKDemoToken.sol";
import {EPKDemoNetwork} from "./demo/EPKDemoNetwork.sol";

/// Registries deployed with releases 2.4.0 and 2.4.1: the patch is named, its base is the release listed before it.
interface IRegistryBefore {
    function fastTrack(address implementation) external;
}

/// @title An urgent patch release on a public test network: list, fast-track, a vault opts in, a new public stack
/// @notice For a release that is a real security fix: it goes out the way an urgent fix would on mainnet, only with the
///         clocks of public test networks (5 minutes instead of 7 days, 2 days and 1 hour):
///         1. `prepare()` creates a small vault on the previous release through the public factory, and gives the
///            council's test key a little gas;
///         2. `start()` deploys the release (its constructor deploys its emergency module) and proposes it in the
///            registries existing vaults use: those with a security council, and the oldest one without;
///         3. `fastTrack()`, with the council's key: the patch is usable at once. The owner's key alone cannot do
///            this, the council's key alone cannot list code;
///         4. the vault's admin opts in with the SDK (`sdk/examples/v2-upgrade.ts <network>`);
///         5. `finish()` checks that the vault runs the release with the same funds, then deploys the registry and
///            the public factory for new vaults: the registry's rules may have changed with the release, and a
///            vault keeps the registry it was created with.
///         Records: deployments/<network>/epk-upgrade-vault.json and epk-release.json. A rehearsal writes none, but with
///         --broadcast they are written before the first transaction leaves. If nothing was sent, put the old record back
///         (git) or delete it; after a `finish()` that sent nothing, take only `factory` and `councilRegistry` out of
///         epk-release.json, the rest is the record of `start()`. If a step stops half way, never repeat it, the registries take each number only once:
///         continue it with --resume and the wallet of that step. Before `prepare()` the epk-upgrade-vault.json of the
///         release before moves to that release's archive; after `finish()` version, implementation, codehash,
///         emergencyModule, registry and factory go into epk-v2.json by hand. Test networks only.
///         For release 2.4.2. The release after it needs changes here: the registry `finish()` deploys takes
///         `fastTrack(implementation, base)`, and then there is one more older registry to list the release in.
///   forge script scripts/v2/ReleaseTestnet.s.sol:ReleaseTestnet --sig "prepare()" --rpc-url $RPC --broadcast --slow
///   ... --sig "start()" ...   ... --sig "fastTrack()" ...
///   cd sdk && npx tsx examples/v2-upgrade.ts <bsc|opbnb>       (schedules, waits 5 minutes, executes)
///   ... --sig "finish()" ...
contract ReleaseTestnet is Script {
    string constant RECORD = "epk-release.json";
    string constant VAULT_RECORD = "epk-upgrade-vault.json";

    /// @dev The key that owns the network's registries.
    function _registryOwnerKey() internal view returns (uint256) {
        require(block.chainid == 97 || block.chainid == 5611, "BSC Testnet or opBNB Testnet only");
        return vm.envUint(block.chainid == 97 ? "V21_ADMIN_PRIVATE_KEY" : "PRIVATE_KEY");
    }

    function _read(string memory name) internal view returns (string memory) {
        return vm.readFile(EPKDemoNetwork.file(name));
    }

    /// @notice A small vault on the release before this one, created like any customer's: through the public factory.
    function prepare() external {
        string memory out = EPKDemoNetwork.file(VAULT_RECORD);
        require(!vm.exists(out), "the upgrade-demo vault exists already");
        string memory s = _read("epk-v2.json");
        EPKVaultFactory factory = EPKVaultFactory(vm.parseJsonAddress(s, ".factory"));
        EPKDemoToken token = EPKDemoToken(vm.parseJsonAddress(s, ".token"));
        address[] memory guardians = new address[](2);
        guardians[0] = vm.addr(vm.envUint("V2_GUARDIAN1_PRIVATE_KEY"));
        guardians[1] = vm.addr(vm.envUint("V2_GUARDIAN2_PRIVATE_KEY"));
        address recovery = vm.addr(vm.envUint("V2_RECOVERY_PRIVATE_KEY"));
        address council = EPKRegistry(factory.registry()).council();
        require(council == vm.addr(vm.envUint("EPK_COUNCIL_PRIVATE_KEY")), "EPK_COUNCIL_PRIVATE_KEY is not the council");

        vm.startBroadcast(vm.envUint("PRIVATE_KEY"));
        EPKVault vault =
            EPKVault(payable(factory.createVault(guardians, 5 minutes, recovery, keccak256(abi.encode("EPK urgent upgrade demo", block.number)))));
        vault.finalizeSetup();
        token.mint(address(vault), 10 ether);
        if (council.balance < 0.001 ether) payable(council).transfer(0.002 ether);
        vm.stopBroadcast();

        string memory o = "upgradeVault";
        vm.serializeAddress(o, "vault", address(vault));
        vm.serializeAddress(o, "factory", address(factory));
        vm.serializeAddress(o, "registry", vault.registry());
        vm.serializeUint(o, "version", vault.vaultVersion());
        EPKDemoNetwork.save(vm.serializeAddress(o, "token", address(token)), out);
        console2.log("upgrade-demo vault", address(vault), "runs", vault.vaultVersion());
    }

    /// @notice Deploys the release and lists it in every registry existing vaults use.
    function start() external {
        string memory before = _read(RECORD);
        string memory v = _read(VAULT_RECORD);
        EPKVault vault = EPKVault(payable(vm.parseJsonAddress(v, ".vault")));
        EPKRegistry registry = EPKRegistry(vault.registry());
        EPKRegistry older = EPKRegistry(vm.parseJsonAddress(before, ".registry"));
        EPKRegistry oldest = EPKRegistry(vm.parseJsonAddress(before, ".registryWithoutCouncil"));
        require(registry != older && older != oldest && registry != oldest, "the record already names this release's registries");

        vm.startBroadcast(_registryOwnerKey());
        EPKVault release = new EPKVault();
        registry.proposeRelease(address(release));
        older.proposeRelease(address(release));
        oldest.proposeRelease(address(release));
        vm.stopBroadcast();

        string memory o = "release";
        vm.serializeUint(o, "chainId", block.chainid);
        vm.serializeUint(o, "version", release.vaultVersion());
        vm.serializeAddress(o, "implementation", address(release));
        vm.serializeBytes32(o, "codehash", address(release).codehash);
        // the release's emergency module: the first contract its constructor created
        vm.serializeAddress(o, "emergencyModule", vm.computeCreateAddress(address(release), 1));
        vm.serializeAddress(o, "registry", address(registry));
        vm.serializeAddress(o, "olderRegistry", address(older));
        vm.serializeAddress(o, "registryWithoutCouncil", address(oldest));
        vm.serializeAddress(o, "council", registry.council());
        vm.serializeString(o, "adminKey", "PRIVATE_KEY");
        vm.serializeAddress(o, "upgradeVault", address(vault));
        vm.serializeAddress(o, "token", vm.parseJsonAddress(v, ".token"));
        vm.serializeUint(
            o, "upgradeVaultTokensBefore", EPKDemoToken(vm.parseJsonAddress(v, ".token")).balanceOf(address(vault))
        );
        EPKDemoNetwork.save(vm.serializeUint(o, "startedAtBlock", block.number), EPKDemoNetwork.file(RECORD));
        console2.log("EPKVault", release.vaultVersion(), address(release));
        console2.log("release window (s):", registry.approvalDelay());
    }

    /// @notice The security council flags the listed patch as urgent.
    function fastTrack() external {
        string memory j = _read(RECORD);
        EPKRegistry registry = EPKRegistry(vm.parseJsonAddress(j, ".registry"));
        address release = vm.parseJsonAddress(j, ".implementation");
        vm.startBroadcast(vm.envUint("EPK_COUNCIL_PRIVATE_KEY"));
        // the vaults of both registries with a council may opt in the urgent way
        EPKRegistry older = EPKRegistry(vm.parseJsonAddress(j, ".olderRegistry"));
        IRegistryBefore(address(registry)).fastTrack(release);
        IRegistryBefore(address(older)).fastTrack(release);
        vm.stopBroadcast();
        require(registry.isApproved(release) && registry.isUrgent(release), "not fast-tracked");
        require(older.isApproved(release) && older.isUrgent(release), "not fast-tracked in the older registry");
        console2.log("fast-tracked by the council", registry.council());
    }

    /// @notice After the SDK upgrade: the demo vault runs the release at the same address with the same funds.
    ///         Then the registry with this release's rules (genesis: this release) and the public factory on it.
    function finish() external {
        string memory file = EPKDemoNetwork.file(RECORD);
        string memory j = vm.readFile(file);
        require(!vm.keyExistsJson(j, ".councilRegistry"), "this release has its registry and factory already");
        address release = vm.parseJsonAddress(j, ".implementation");
        address council = vm.parseJsonAddress(j, ".council");
        EPKVault vault = EPKVault(payable(vm.parseJsonAddress(j, ".upgradeVault")));
        require(vault.vaultVersion() == EPKVault(payable(release)).vaultVersion(), "the vault does not run the release yet");
        require(
            EPKDemoToken(vm.parseJsonAddress(j, ".token")).balanceOf(address(vault))
                == vm.parseJsonUint(j, ".upgradeVaultTokensBefore"),
            "funds changed"
        );
        uint256 pk = _registryOwnerKey();

        vm.startBroadcast(pk);
        EPKRegistry registry = new EPKRegistry(vm.addr(pk), release, council);
        EPKVaultFactory factory = new EPKVaultFactory(release, address(registry));
        vm.stopBroadcast();

        require(registry.isApproved(release) && registry.council() == council, "registry setup");
        console2.log("vault", address(vault), "runs version", vault.vaultVersion());
        console2.log("registry for new vaults:", address(registry));
        console2.log("factory for new vaults:", address(factory));
        if (EPKDemoNetwork.rehearsal()) return;
        vm.writeJson(vm.toString(address(registry)), file, ".councilRegistry");
        vm.writeJson(vm.toString(address(factory)), file, ".factory");
    }
}
