// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import {EPKVault} from "../../contracts/v2/EPKVault.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {DeployMainnet} from "../../scripts/v2/DeployMainnet.s.sol";

/// Stand-in for a Safe: only what the deployment script reads.
contract FakeSafe {
    uint256 public getThreshold;
    address[] internal _owners;
    address[] internal _modules;

    constructor(uint256 threshold, address[] memory owners) {
        getThreshold = threshold;
        _owners = owners;
    }

    function enableModule(address module) external {
        _modules.push(module);
    }

    function getModulesPaginated(address, uint256) external view returns (address[] memory, address) {
        return (_modules, address(1));
    }

    function getOwners() external view returns (address[] memory) {
        return _owners;
    }
}

/// Reports the version of the release and has a child where the emergency module would be.
contract SaysItIsTheRelease {
    uint64 public immutable vaultVersion;

    constructor(uint64 version) {
        vaultVersion = version;
        new FakeSafe(0, new address[](0));
    }
}

/// The mainnet deployment script: what it refuses, and what it deploys (local chain, nothing is sent).
contract DeployMainnetTest is Test {
    DeployMainnet script;
    address owner;
    address council;

    function setUp() public {
        vm.chainId(56);
        script = new DeployMainnet();
        owner = _safe(2, 1, 3);
        council = _safe(2, 4, 3);
    }

    /// A multisig of `n` people numbered from `first`.
    function _safe(uint256 threshold, uint160 first, uint256 n) internal returns (address) {
        address[] memory people = new address[](n);
        for (uint160 i = 0; i < n; i++) {
            people[i] = address(0x1000 + first + i);
        }
        return address(new FakeSafe(threshold, people));
    }

    function test_deploysTheRecordedReleaseOnProductionDelays() public {
        script.check(owner, council);
        DeployMainnet.Deployed memory d = script.deploy(owner, council);
        script.verify(d, owner, council);

        // a customer can create a vault at once, on production rules
        address[] memory guardians = new address[](2);
        guardians[0] = makeAddr("g1");
        guardians[1] = makeAddr("g2");
        vm.expectRevert(EPKVault.BadDelay.selector);
        d.factory.createVault(guardians, 1 hours - 1, makeAddr("recovery"), bytes32("a"));
        EPKVault v = EPKVault(payable(d.factory.createVault(guardians, 1 days, makeAddr("recovery"), bytes32("a"))));
        v.finalizeSetup();
        assertEq(v.vaultVersion(), 20_402);
        assertEq(v.registry(), address(d.registry));
    }

    /// `record()` writes down only this code: one address typed wrong, or a contract that merely says it is the
    /// release, is refused.
    function test_onlyThisCodeIsRecorded() public {
        DeployMainnet.Deployed memory d = script.deploy(owner, council);
        script.verify(d, owner, council);
        DeployMainnet.Deployed memory e = script.deploy(owner, council);

        address fake = address(new SaysItIsTheRelease(d.implementation.vaultVersion()));
        e.implementation = EPKVault(payable(fake));
        e.registry = new EPKRegistry(owner, fake, council);
        e.factory = new EPKVaultFactory(fake, address(e.registry));
        vm.expectRevert("the vault is not this code");
        script.verify(e, owner, council);

        e = script.deploy(owner, council);
        e.registry = new EPKRegistry(owner, address(e.implementation), makeAddr("another council"));
        vm.expectRevert("the registry is not this code");
        script.verify(e, owner, council);

        e = script.deploy(owner, council);
        e.registry = d.registry; // the same code, but it lists another vault
        e.factory = new EPKVaultFactory(address(e.implementation), address(e.registry));
        vm.expectRevert("genesis release");
        script.verify(e, owner, council);

        e = script.deploy(owner, council);
        e.factory = d.factory;
        vm.expectRevert("the factory is not this code");
        script.verify(e, owner, council);

        e = script.deploy(owner, council);
        vm.etch(vm.computeCreateAddress(address(e.implementation), 1), hex"00");
        vm.expectRevert("the module is not this code");
        script.verify(e, owner, council);
    }

    function test_onlySupportedMainnets() public {
        vm.chainId(204);
        script.check(owner, council);
        uint256[4] memory others = [uint256(1), 97, 5611, 31337];
        for (uint256 i = 0; i < others.length; i++) {
            vm.chainId(others[i]);
            vm.expectRevert(abi.encodeWithSelector(DeployMainnet.NotAMainnet.selector, others[i]));
            script.check(owner, council);
        }
    }

    function test_ownerAndCouncilMustBeStrongMultisigs() public {
        address eoa = makeAddr("one person");
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.NotAMultisig.selector, "registry owner", eoa));
        script.check(eoa, council);
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.NotAMultisig.selector, "security council", address(this)));
        script.check(owner, address(this));
        address oneSignature = _safe(1, 7, 3);
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.WeakMultisig.selector, "security council", 1, 3));
        script.check(owner, oneSignature);
        address noSpare = _safe(2, 7, 2); // one lost key would end it
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.WeakMultisig.selector, "registry owner", 2, 2));
        script.check(noSpare, council);
    }

    /// A Safe module acts without the owners' signatures: one key behind it would hold both roles.
    function test_multisigsWithModulesAreRefused() public {
        address module = makeAddr("module");
        FakeSafe(council).enableModule(module);
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.HasModules.selector, "security council", module));
        script.check(owner, council);
    }

    /// A guard is asked before every transaction and can refuse them all, for good.
    function test_multisigsWithAGuardAreRefused() public {
        address guard = makeAddr("guard");
        vm.store(owner, keccak256("guard_manager.guard.address"), bytes32(uint256(uint160(guard))));
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.HasGuard.selector, "registry owner", guard));
        script.check(owner, council);
    }

    /// Whoever calls a Safe with an unknown function reaches its fallback handler in the Safe's name.
    function test_aSafeWhoseHandlerIsTheRegistryIsRefused() public {
        DeployMainnet.Deployed memory d = script.deploy(owner, council);
        bytes32 slot = keccak256("fallback_manager.handler.address");
        vm.store(council, slot, bytes32(uint256(uint160(makeAddr("another handler")))));
        script.verify(d, owner, council);
        vm.store(council, slot, bytes32(uint256(uint160(address(d.registry)))));
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.HandlerIsTheRegistry.selector, council));
        script.verify(d, owner, council);
    }

    /// An ordinary account may borrow a Safe's code (EIP-7702); its own key still acts alone.
    function test_anAccountWithBorrowedCodeIsNoMultisig() public {
        address person = makeAddr("person");
        vm.etch(person, abi.encodePacked(hex"ef0100", council));
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.NotAMultisig.selector, "security council", person));
        script.check(owner, person);
    }

    /// The addresses follow from the deployer and its nonce, so no other contract can be written down.
    function test_theAddressesFollowFromTheDeployer() public {
        uint256 nonce = vm.getNonce(address(script));
        DeployMainnet.Deployed memory d = script.deploy(owner, council);
        DeployMainnet.Deployed memory e = script.at(address(script), nonce);
        assertEq(address(e.implementation), address(d.implementation));
        assertEq(address(e.registry), address(d.registry));
        assertEq(address(e.factory), address(d.factory));
    }

    function test_aRegistryWithAnotherReleaseIsNotRecorded() public {
        DeployMainnet.Deployed memory d = script.deploy(owner, council);
        address other = address(new SaysItIsTheRelease(d.implementation.vaultVersion() + 1));
        vm.prank(owner);
        d.registry.proposeRelease(other);
        vm.expectRevert("more than one release");
        script.verify(d, owner, council);
    }

    function test_theSamePeopleCannotActForBoth() public {
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.SameAddress.selector, owner));
        script.check(owner, owner);
        address samePeople = _safe(2, 2, 3); // shares persons 2 and 3 with the owner: enough for both thresholds
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.SameSigners.selector, 2));
        script.check(owner, samePeople);
        script.check(owner, _safe(2, 3, 3)); // one shared person is not enough for either
        // owner 2 of {1,2,3}, council 3 of {2,3,4,5}: three people of the council would include two of the owner
        address bigger = _safe(3, 2, 4);
        vm.expectRevert(abi.encodeWithSelector(DeployMainnet.SameSigners.selector, 2));
        script.check(owner, bigger);
    }
}
