// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Script.sol";
import "forge-std/console2.sol";

import {EPKVault, EPKVaultEmergency} from "../../contracts/v2/EPKVault.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";

/// The part of a Safe multisig this script reads.
interface IMultisig {
    function getThreshold() external view returns (uint256);
    function getOwners() external view returns (address[] memory);
    /// Modules act without the owners' signatures; the list starts at address(1).
    function getModulesPaginated(address start, uint256 pageSize) external view returns (address[] memory array, address next);
}

/// @title Mainnet deployment of the audited EPK release (docs/MAINNET_DEPLOYMENT.md)
/// @notice NOT RUN YET: EPK goes to a mainnet only after the independent audit. The registry's council and every
///         vault's registry are fixed for life, so this script checks before it deploys that
///         - the compiled code is byte for byte the release recorded in deployments/release-<version>.json;
///         - the registry owner and the security council are two different multisigs, each needs at least two
///           signatures and still works after one lost key, the same people cannot act for both alone, and neither
///           is an account with a key of its own (EIP-7702), has a module that could act without signatures, or a
///           guard that could block it. That each is a genuine Safe is checked by hand before (see the document);
///         - the operator typed the confirmation phrase.
///         NEVER continue a run with --resume: Foundry then sends the transactions it has stored, also those of a
///         rehearsal, without running this script, so without any of these checks. Start again instead.
///         No private key is read: sign with a hardware wallet or a keystore (--ledger / --account).
///
///         Rehearsal, sends nothing (a fork of the live chain):
///   EPK_OWNER=0x… EPK_COUNCIL=0x… forge script scripts/v2/DeployMainnet.s.sol:DeployMainnet --rpc-url $MAINNET_RPC
///         After the real run, once every transaction is mined, `record(deployer, nonce)` checks the three contracts on
///         the chain and writes deployments/<network>/epk-v2.json (it sends nothing). Their addresses follow from the
///         deployer and its nonce before the first of them (the run prints both): nobody else can put code there.
contract DeployMainnet is Script {
    string public constant CONFIRMATION = "The audit of this EPK release is finished and IBITI Labs approves this deployment";

    struct Deployed {
        EPKVault implementation;
        EPKRegistry registry;
        EPKVaultFactory factory;
    }

    error NotAMainnet(uint256 chainId);
    error NotConfirmed();
    error NotTheRecordedCode(string name, bytes32 recorded, bytes32 compiled);
    error NotAMultisig(string role, address account);
    error WeakMultisig(string role, uint256 threshold, uint256 signers);
    error SameSigners(uint256 shared);
    error SameAddress(address account);
    error HasModules(string role, address module);
    error HasGuard(string role, address guard);
    error HandlerIsTheRegistry(address account);

    /// @dev Where a Safe keeps its transaction guard.
    bytes32 internal constant GUARD_SLOT = keccak256("guard_manager.guard.address");
    /// @dev Where a Safe keeps its fallback handler: whoever calls the Safe with an unknown function reaches it, in the
    ///      Safe's name and without a signature.
    bytes32 internal constant HANDLER_SLOT = keccak256("fallback_manager.handler.address");

    function run() external returns (Deployed memory d) {
        address owner = vm.envAddress("EPK_OWNER");
        address council = vm.envAddress("EPK_COUNCIL");
        bool live = vm.isContext(VmSafe.ForgeContext.ScriptBroadcast);
        if (live && keccak256(bytes(vm.envOr("EPK_MAINNET_CONFIRM", string("")))) != keccak256(bytes(CONFIRMATION))) {
            revert NotConfirmed();
        }
        require(!vm.exists(string.concat(network(), "/epk-v2.json")), "EPK: this network already has a record");

        check(owner, council);
        vm.startBroadcast();
        (, address deployer,) = vm.readCallers();
        uint256 nonce = vm.getNonce(deployer);
        d = deploy(owner, council);
        vm.stopBroadcast();
        Deployed memory e = at(deployer, nonce);
        require(e.implementation == d.implementation && e.registry == d.registry && e.factory == d.factory, "addresses");
        verify(d, owner, council);

        console2.log("registry owner (lists releases)", owner);
        console2.log("security council (flags a patch as urgent)", council);
        console2.log("EPKVault", d.implementation.vaultVersion(), address(d.implementation));
        console2.log("registry", address(d.registry));
        console2.log("factory", address(d.factory));
        if (live) console2.log("when all of it is mined: record(deployer, nonce) with", deployer, nonce);
        else console2.log("rehearsal: nothing was sent");
    }

    /// @notice The three contracts a deployer creates one after the other, starting at this nonce.
    function at(address deployer, uint256 nonce) public pure returns (Deployed memory d) {
        d.implementation = EPKVault(payable(vm.computeCreateAddress(deployer, nonce)));
        d.registry = EPKRegistry(vm.computeCreateAddress(deployer, nonce + 1));
        d.factory = EPKVaultFactory(vm.computeCreateAddress(deployer, nonce + 2));
    }

    /// @notice The record of a deployment, from what is really on the chain: a broadcast that stopped half way leaves
    ///         no record of contracts that do not exist.
    function record(address deployer, uint256 nonce) external {
        string memory file = string.concat(network(), "/epk-v2.json");
        require(!vm.exists(file), "EPK: this network already has a record");
        address owner = vm.envAddress("EPK_OWNER");
        address council = vm.envAddress("EPK_COUNCIL");
        check(owner, council);
        Deployed memory d = at(deployer, nonce);
        verify(d, owner, council);
        _write(file, d, owner, council);
    }

    /// @notice deployments/<network> of a supported mainnet; any other chain reverts.
    function network() public view returns (string memory) {
        if (block.chainid == 56) return "deployments/bsc-mainnet";
        if (block.chainid == 204) return "deployments/opbnb-mainnet";
        revert NotAMainnet(block.chainid);
    }

    /// @notice Everything that must hold before a transaction is sent.
    function check(address owner, address council) public view {
        network();
        string memory j = vm.readFile("deployments/release-2.4.2.json");
        _same(j, "EPKVault", keccak256(type(EPKVault).creationCode));
        _same(j, "EPKRegistry", keccak256(type(EPKRegistry).creationCode));
        _same(j, "EPKVaultFactory", keccak256(type(EPKVaultFactory).creationCode));

        if (owner == council) revert SameAddress(owner);
        (uint256 ownerNeeds, address[] memory a) = _multisig("registry owner", owner);
        (uint256 councilNeeds, address[] memory b) = _multisig("security council", council);
        uint256 shared = 0;
        for (uint256 i = 0; i < a.length; i++) {
            for (uint256 k = 0; k < b.length; k++) {
                if (a[i] == b[k]) shared++;
            }
        }
        // enough people for one role must never include enough people for the other: they could list code AND flag it urgent
        if (shared >= ownerNeeds || shared >= councilNeeds) revert SameSigners(shared);
    }

    function deploy(address owner, address council) public returns (Deployed memory d) {
        d.implementation = new EPKVault();
        d.registry = new EPKRegistry(owner, address(d.implementation), council);
        d.factory = new EPKVaultFactory(address(d.implementation), address(d.registry));
    }

    /// @dev The code a fresh copy of the vault would have at the address `impl`: its only immutables are its own
    ///      address and that of the emergency module it creates.
    function _codeAt(address impl) internal returns (bytes32) {
        address fresh = address(new EPKVault());
        bytes memory code = fresh.code;
        address[2] memory from = [fresh, vm.computeCreateAddress(fresh, 1)];
        address[2] memory to = [impl, vm.computeCreateAddress(impl, 1)];
        for (uint256 i = 0; i + 20 <= code.length; i++) {
            for (uint256 k = 0; k < 2; k++) {
                bytes20 a = bytes20(from[k]);
                uint256 j = 0;
                while (j < 20 && code[i + j] == a[j]) j++;
                if (j != 20) continue;
                for (j = 0; j < 20; j++) code[i + j] = bytes20(to[k])[j];
                break;
            }
        }
        return keccak256(code);
    }

    /// @notice What was deployed is what was meant: the code of all four contracts, the roles, production delays.
    ///         The code is compared with fresh copies made in this simulation; nothing is sent.
    function verify(Deployed memory d, address owner, address council) public {
        address impl = address(d.implementation);
        // a Safe whose fallback handler is the registry would let any stranger act as registry owner or council
        address[2] memory safes = [owner, council];
        for (uint256 i = 0; i < 2; i++) {
            if (uint256(vm.load(safes[i], HANDLER_SLOT)) == uint160(address(d.registry))) revert HandlerIsTheRegistry(safes[i]);
        }
        require(impl.codehash == _codeAt(impl), "the vault is not this code");
        require(
            vm.computeCreateAddress(impl, 1).codehash == address(new EPKVaultEmergency()).codehash, "the module is not this code"
        );
        require(
            address(d.registry).codehash == address(new EPKRegistry(owner, impl, council)).codehash, "the registry is not this code"
        );
        require(
            address(d.factory).codehash == address(new EPKVaultFactory(impl, address(d.registry))).codehash, "the factory is not this code"
        );
        require(d.implementation.vaultVersion() == 20_402, "version");
        require(d.registry.owner() == owner && d.registry.council() == council, "registry roles");
        require(d.registry.pendingOwner() == address(0), "pending owner");
        require(d.registry.allReleases().length == 1, "more than one release");
        require(d.registry.isApproved(impl) && d.registry.latestRelease() == impl, "genesis release");
        require(d.registry.approvalDelay() == 7 days, "not the production release window");
        require(d.factory.implementation() == impl && d.factory.registry() == address(d.registry), "factory");
    }

    function _same(string memory j, string memory name, bytes32 compiled) internal pure {
        bytes32 recorded = vm.parseJsonBytes32(j, string.concat(".creationCodeHash.", name));
        if (recorded != compiled) revert NotTheRecordedCode(name, recorded, compiled);
    }

    function _multisig(string memory role, address account) internal view returns (uint256 needs, address[] memory signers) {
        // code that starts with 0xEF is an account that borrows a contract's code (EIP-7702): its own key acts alone
        if (account.code.length == 0 || account.code[0] == 0xef) revert NotAMultisig(role, account);
        try IMultisig(account).getThreshold() returns (uint256 t) {
            needs = t;
        } catch {
            revert NotAMultisig(role, account);
        }
        signers = IMultisig(account).getOwners();
        // at least two signatures, and one lost key must not end it
        if (needs < 2 || signers.length <= needs) revert WeakMultisig(role, needs, signers.length);
        // a module acts without any of these signatures
        try IMultisig(account).getModulesPaginated(address(1), 1) returns (address[] memory modules, address) {
            if (modules.length != 0) revert HasModules(role, modules[0]);
        } catch {
            revert NotAMultisig(role, account);
        }
        // a guard is asked before every transaction, also before the one that would remove it
        address guard = address(uint160(uint256(vm.load(account, GUARD_SLOT))));
        if (guard != address(0)) revert HasGuard(role, guard);
    }

    function _write(string memory file, Deployed memory d, address owner, address council) internal {
        vm.createDir(network(), true);
        string memory o = "mainnet";
        vm.serializeUint(o, "chainId", block.chainid);
        vm.serializeUint(o, "version", d.implementation.vaultVersion());
        vm.serializeAddress(o, "implementation", address(d.implementation));
        vm.serializeBytes32(o, "codehash", address(d.implementation).codehash);
        vm.serializeAddress(o, "emergencyModule", vm.computeCreateAddress(address(d.implementation), 1));
        vm.serializeAddress(o, "registry", address(d.registry));
        vm.serializeAddress(o, "owner", owner);
        vm.serializeAddress(o, "council", council);
        vm.writeJson(vm.serializeAddress(o, "factory", address(d.factory)), file);
    }
}
