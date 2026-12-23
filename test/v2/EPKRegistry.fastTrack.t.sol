// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import {EPKVault} from "../../contracts/v2/EPKVault.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";

/// A patch release of 2.4.1 (2.4.2): no new storage, nothing to migrate.
contract EPKVault242 is EPKVault {
    function vaultVersion() public pure override returns (uint64) {
        return 20_402;
    }

    function _migrate(uint64) internal override reinitializer(2) {}
}

/// A minor release (2.5.0): never eligible for the fast track.
contract EPKVault250 is EPKVault {
    function vaultVersion() public pure override returns (uint64) {
        return 20_500;
    }

    function _migrate(uint64) internal override reinitializer(2) {}
}

/// A second patch release of 2.4 (2.4.3).
contract EPKVault243 is EPKVault {
    function vaultVersion() public pure override returns (uint64) {
        return 20_403;
    }

    function _migrate(uint64) internal override reinitializer(2) {}
}

/// A patch of the minor release (2.5.1).
contract EPKVault251 is EPKVault {
    function vaultVersion() public pure override returns (uint64) {
        return 20_501;
    }

    function _migrate(uint64) internal override reinitializer(2) {}
}

/// A registry from before the fast track: no isUrgent(); every listed release is approved.
contract OldRegistry {
    mapping(address => uint64) public versionOf;

    constructor(address genesis) {
        versionOf[genesis] = EPKVault(payable(genesis)).vaultVersion();
    }

    function list(address impl) external {
        versionOf[impl] = EPKVault(payable(impl)).vaultVersion();
    }

    function isApproved(address impl) external view returns (bool) {
        return versionOf[impl] != 0;
    }
}

/// An OldRegistry that succeeds without data on every call it does not know.
contract SilentRegistry is OldRegistry {
    constructor(address genesis) OldRegistry(genesis) {}

    fallback() external {}
}

/// Fast track for urgent security fixes: an independent security council may make an already-proposed
/// PATCH release usable at once. The registry owner (IBITI) alone cannot skip the public window, the
/// council alone cannot list code, and every vault still opts in itself: from vault release 2.4.0 it
/// waits only its own timelock for such a fix (1 hour minimum on mainnets), and its guardians can veto.
/// Local chain 31337 runs the production rules (7-day window, 2-day upgrade floor, 1-hour minimum timelock).
contract EPKRegistryFastTrackTest is Test {
    bytes32 constant IMPL_SLOT = 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;
    uint256 constant DELAY = 1 hours; // the vault's own timelock (production minimum)

    EPKVault genesis;
    EPKVault242 patch;
    EPKVault250 minor;
    EPKRegistry registry;
    EPKVaultFactory factory;
    EPKVault vault;

    address ibiti = makeAddr("ibiti"); // registry owner
    address council = makeAddr("council"); // the security council's multisig
    address admin = makeAddr("admin"); // the vault owner
    address guardian = makeAddr("guardian");
    address guardian2 = makeAddr("guardian2");
    address recoveryKey = makeAddr("recovery");
    address stranger = makeAddr("stranger");

    function setUp() public {
        _deploy(council);
    }

    function _deploy(address council_) internal {
        genesis = new EPKVault();
        patch = new EPKVault242();
        minor = new EPKVault250();
        registry = new EPKRegistry(ibiti, address(genesis), council_);
        factory = new EPKVaultFactory(address(genesis), address(registry));
        address[] memory g = new address[](2);
        g[0] = guardian;
        g[1] = guardian2;
        vm.prank(admin);
        vault = EPKVault(payable(factory.createVault(g, DELAY, recoveryKey, bytes32("ft"))));
        vm.prank(admin);
        vault.finalizeSetup();
    }

    function _propose(address impl) internal {
        vm.prank(ibiti);
        registry.proposeRelease(impl);
    }

    function _impl() internal view returns (address) {
        return address(uint160(uint256(vm.load(address(vault), IMPL_SLOT))));
    }

    // ---------------------------------------------------------------- who may do what

    function test_councilMakesAProposedPatchUsableAtOnce() public {
        _propose(address(patch));
        assertFalse(registry.isApproved(address(patch)), "still in its 7-day window");

        vm.expectEmit(address(registry));
        emit EPKRegistry.ReleaseFastTracked(address(patch), 20_402);
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));

        assertTrue(registry.isApproved(address(patch)));
        (, uint64 activeAt,,) = registry.releases(address(patch));
        assertEq(activeAt, block.timestamp);
    }

    function test_ownerAloneCannotSkipTheWindow() public {
        _propose(address(patch));
        vm.prank(ibiti);
        vm.expectRevert(EPKRegistry.NotCouncil.selector);
        registry.fastTrack(address(patch), address(genesis));
    }

    function test_strangerCannotFastTrack() public {
        _propose(address(patch));
        vm.prank(stranger);
        vm.expectRevert(EPKRegistry.NotCouncil.selector);
        registry.fastTrack(address(patch), address(genesis));
    }

    function test_councilCannotListCode() public {
        vm.prank(council);
        vm.expectRevert(EPKRegistry.NotOwner.selector);
        registry.proposeRelease(address(patch));
    }

    function test_unlistedCodeCannotBeFastTracked() public {
        vm.prank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.UnknownRelease.selector, address(patch)));
        registry.fastTrack(address(patch), address(genesis));
    }

    function test_onlyPatchReleases() public {
        _propose(address(minor));
        vm.prank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.NotAPatch.selector, uint64(20_401), uint64(20_500)));
        registry.fastTrack(address(minor), address(genesis));
        assertFalse(registry.isApproved(address(minor)), "a minor release keeps its full window");
    }

    function test_revokedReleaseCannotBeFastTracked() public {
        _propose(address(patch));
        vm.prank(ibiti);
        registry.revokeRelease(address(patch));
        vm.prank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.NotPending.selector, address(patch)));
        registry.fastTrack(address(patch), address(genesis));
    }

    // ------------------------------------------------- 2.4.1: the council is never the owner

    /// One address in both roles could list code and flag it urgent by itself, so the registry refuses it at
    /// creation and in every later ownership transfer.
    function test_councilCannotBeTheOwner() public {
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.CouncilIsOwner.selector, ibiti));
        new EPKRegistry(ibiti, address(genesis), ibiti);

        vm.prank(ibiti);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.CouncilIsOwner.selector, council));
        registry.transferOwnership(council);
        assertEq(registry.pendingOwner(), address(0));

        // any other address still can
        vm.prank(ibiti);
        registry.transferOwnership(stranger);
        vm.prank(stranger);
        registry.acceptOwnership();
        assertEq(registry.owner(), stranger);
    }

    // ------------------------------------------------- a patch only on top of a reviewed release

    /// A patch of a minor release still in its public window cannot be fast-tracked: otherwise the whole
    /// new minor release would skip its window inside the "patch".
    function test_patchOfAPendingReleaseCannotBeFastTracked() public {
        EPKVault251 patchOfMinor = new EPKVault251();
        _propose(address(minor)); // 2.5.0: 7-day window running
        _propose(address(patchOfMinor)); // 2.5.1
        vm.startPrank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.BaseNotReviewed.selector, address(minor)));
        registry.fastTrack(address(patchOfMinor), address(minor));
        // naming another base does not help: it must be of the same major.minor
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.NotAPatch.selector, uint64(20_401), uint64(20_501)));
        registry.fastTrack(address(patchOfMinor), address(genesis));
        // nor does code that was never listed, or the patch itself
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.BaseNotReviewed.selector, address(patch)));
        registry.fastTrack(address(patchOfMinor), address(patch));
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.BaseNotReviewed.selector, address(patchOfMinor)));
        registry.fastTrack(address(patchOfMinor), address(patchOfMinor));
        vm.stopPrank();
        assertFalse(registry.isApproved(address(patchOfMinor)));
    }

    /// The same for a minor release that was revoked inside its window: it never had one, also not later.
    function test_patchOfAReleaseRevokedInsideItsWindowCannotBeFastTracked() public {
        EPKVault251 patchOfMinor = new EPKVault251();
        _propose(address(minor));
        vm.prank(ibiti);
        registry.revokeRelease(address(minor));
        vm.warp(vm.getBlockTimestamp() + 30 days);
        vm.prank(council);
        registry.revokeRelease(address(minor)); // a second time changes nothing
        _propose(address(patchOfMinor));
        vm.prank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.BaseNotReviewed.selector, address(minor)));
        registry.fastTrack(address(patchOfMinor), address(minor));

        vm.warp(vm.getBlockTimestamp() + registry.APPROVAL_DELAY());
        assertTrue(registry.isApproved(address(patchOfMinor)), "after its own window 2.5.1 is usable");
        assertFalse(registry.isUrgent(address(patchOfMinor)));
    }

    /// Once the minor release has passed its window, an urgent patch of it can be fast-tracked.
    function test_patchOfAReleasePastItsWindowCanBeFastTracked() public {
        EPKVault251 patchOfMinor = new EPKVault251();
        _propose(address(minor));
        vm.warp(block.timestamp + registry.APPROVAL_DELAY());
        assertTrue(registry.isApproved(address(minor)));
        _propose(address(patchOfMinor));
        vm.prank(council);
        registry.fastTrack(address(patchOfMinor), address(minor));
        assertTrue(registry.isApproved(address(patchOfMinor)));
        assertTrue(registry.isUrgent(address(patchOfMinor)));
    }

    /// Patches chain: a second urgent patch may follow a first one that was itself fast-tracked.
    function test_patchOnAFastTrackedPatchCanBeFastTracked() public {
        _propose(address(patch)); // 2.4.2 on top of the genesis 2.4.1
        assertEq(registry.latestRelease(), address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        EPKVault243 patch2 = new EPKVault243();
        _propose(address(patch2));
        vm.prank(council);
        registry.fastTrack(address(patch2), address(patch));
        assertTrue(registry.isApproved(address(patch2)));
    }

    // ------------------------------------------------- the urgent path is never blocked by another release

    /// 2.5.0 is in its public week when a critical bug is found in 2.4.1: the fix goes out at once.
    function test_urgentFixWhileAFeatureReleaseWaits() public {
        _propose(address(minor));
        vm.warp(block.timestamp + 1 days);
        _propose(address(patch)); // 2.4.2, listed after 2.5.0
        assertEq(registry.latestRelease(), address(minor), "the highest version stays the latest");
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, DELAY);
        assertEq(vault.vaultVersion(), 20_402);
        assertFalse(registry.isApproved(address(minor)), "2.5.0 keeps its full window");
        // and the vault can still move on to 2.5.0 later
        vm.warp(vm.getBlockTimestamp() + registry.APPROVAL_DELAY());
        vm.prank(admin);
        vault.scheduleUpgrade(address(minor), bytes32(uint256(1)));
    }

    /// A bad urgent patch is revoked at once; its correction is still an urgent patch, whichever base is named.
    function test_correctionOfARevokedPatchIsStillUrgent() public {
        _propose(address(patch));
        vm.startPrank(council);
        registry.fastTrack(address(patch), address(genesis));
        registry.revokeRelease(address(patch));
        vm.stopPrank();
        assertFalse(registry.isApproved(address(patch)));
        EPKVault243 correction = new EPKVault243();
        _propose(address(correction));
        uint256 snap = vm.snapshotState();
        vm.prank(council);
        registry.fastTrack(address(correction), address(genesis));
        assertTrue(registry.isApproved(address(correction)));
        vm.revertToState(snap);
        vm.prank(council);
        registry.fastTrack(address(correction), address(patch));
        assertTrue(registry.isApproved(address(correction)));
    }

    /// The release with the bug may be revoked before its fix is flagged: the order does not matter.
    function test_baseMayBeRevokedBeforeTheFixIsFlagged() public {
        vm.prank(council);
        registry.revokeRelease(address(genesis));
        _propose(address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        assertTrue(registry.isApproved(address(patch)));
    }

    /// Junk listed with a stolen owner key neither closes the urgent path nor uses up version numbers.
    function test_junkReleasesDoNotBurnVersionNumbers() public {
        EPKVault242 junk = new EPKVault242();
        _propose(address(junk)); // a fake 2.4.2
        _propose(address(minor)); // a fake 2.5.0
        vm.prank(ibiti);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.VersionTaken.selector, uint64(20_402), address(junk)));
        registry.proposeRelease(address(patch));
        vm.startPrank(council);
        registry.revokeRelease(address(junk));
        registry.revokeRelease(address(minor));
        vm.stopPrank();

        _propose(address(patch)); // the honest 2.4.2 takes the number back
        assertEq(registry.releaseOf(20_402), address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        assertTrue(registry.isApproved(address(patch)));
        vm.warp(block.timestamp + 365 days);
        assertFalse(registry.isApproved(address(junk)));
        assertFalse(registry.isApproved(address(minor)));
    }

    /// A number some vault may be running is never given to other code: those vaults could not take the correction.
    function test_numberOfAUsableReleaseIsNeverReused() public {
        _propose(address(patch));
        vm.startPrank(council);
        registry.fastTrack(address(patch), address(genesis));
        registry.revokeRelease(address(patch));
        registry.revokeRelease(address(patch)); // twice changes nothing
        vm.stopPrank();
        EPKVault242 again = new EPKVault242();
        vm.prank(ibiti);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.VersionTaken.selector, uint64(20_402), address(patch)));
        registry.proposeRelease(address(again));

        _propose(address(minor)); // the same for one that went through its window
        vm.warp(block.timestamp + 7 days);
        vm.prank(council);
        registry.revokeRelease(address(minor));
        EPKVault250 minorAgain = new EPKVault250();
        vm.prank(ibiti);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.VersionTaken.selector, uint64(20_500), address(minor)));
        registry.proposeRelease(address(minorAgain));
    }

    /// Everything ever listed can be read, so a wallet finds the newest usable release although junk with a higher
    /// number was listed once.
    function test_everyListedReleaseCanBeRead() public {
        _propose(address(minor));
        vm.prank(council);
        registry.revokeRelease(address(minor));
        _propose(address(patch));
        assertEq(registry.latestRelease(), address(minor));
        address[] memory all = registry.allReleases();
        assertEq(all.length, 3);
        assertEq(all[0], address(genesis));
        assertEq(all[1], address(minor));
        assertEq(all[2], address(patch));
    }

    /// Nothing at or below the first release is ever listed, whatever happened to it.
    function test_nothingOlderThanTheFirstRelease() public {
        EPKRegistry r = new EPKRegistry(ibiti, address(patch), council); // genesis 2.4.2
        assertEq(r.genesisVersion(), 20_402);
        vm.prank(council);
        r.revokeRelease(address(patch));
        vm.startPrank(ibiti);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.VersionTooOld.selector, uint64(20_402), uint64(20_401)));
        r.proposeRelease(address(genesis));
        EPKVault242 again = new EPKVault242();
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.VersionTooOld.selector, uint64(20_402), uint64(20_402)));
        r.proposeRelease(address(again));
        vm.stopPrank();
    }

    function test_activeReleaseHasNothingToFastTrack() public {
        _propose(address(patch));
        vm.warp(block.timestamp + registry.APPROVAL_DELAY());
        vm.prank(council);
        vm.expectRevert(abi.encodeWithSelector(EPKRegistry.NotPending.selector, address(patch)));
        registry.fastTrack(address(patch), address(genesis));
    }

    function test_noCouncilNoFastTrack() public {
        _deploy(address(0));
        _propose(address(patch));
        vm.prank(address(0));
        vm.expectRevert(EPKRegistry.NotCouncil.selector);
        registry.fastTrack(address(patch), address(genesis));
        vm.prank(address(0));
        vm.expectRevert(EPKRegistry.NotOwnerOrCouncil.selector);
        registry.revokeRelease(address(patch));
    }

    /// If the owner's key is stolen and used to propose bad code, the council stops it at once.
    function test_councilCanRevokeInstantly() public {
        _propose(address(patch));
        vm.prank(council);
        registry.revokeRelease(address(patch));
        vm.warp(block.timestamp + registry.APPROVAL_DELAY());
        assertFalse(registry.isApproved(address(patch)));

        vm.prank(stranger);
        vm.expectRevert(EPKRegistry.NotOwnerOrCouncil.selector);
        registry.revokeRelease(address(genesis));
    }

    // ---------------------------------------------------------------- the vault still decides

    function _schedule(address impl) internal returns (bytes memory op, bytes32 id) {
        op = vault.upgradeOperationData(impl);
        vm.prank(admin);
        id = vault.scheduleUpgrade(impl, bytes32(0));
    }

    function _executeAfter(bytes memory op, uint256 wait) internal {
        vm.warp(block.timestamp + wait - 1);
        vm.prank(admin);
        vm.expectRevert(EPKVault.OperationNotReady.selector);
        vault.executeScheduled(op, bytes32(0));
        vm.warp(block.timestamp + 1);
        vm.prank(admin);
        vault.executeScheduled(op, bytes32(0));
    }

    /// A fast-tracked fix waits only the vault's own timelock (1 hour here, the production minimum)
    /// instead of the 2-day upgrade wait.
    function test_urgentFixInstallsAfterTheVaultsOwnTimelock() public {
        _propose(address(patch));
        assertFalse(registry.isUrgent(address(patch)));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        assertTrue(registry.isUrgent(address(patch)));

        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, DELAY);
        assertEq(_impl(), address(patch));
        assertEq(vault.vaultVersion(), 20_402);
    }

    /// An owner who chose a longer timelock for their vault keeps it, even for an urgent fix.
    function test_urgentFixRespectsALongerTimelock() public {
        bytes memory raise = abi.encodeCall(EPKVault.setDelay, (1 days));
        vm.prank(admin);
        vault.schedule(raise, bytes32("d"));
        vm.warp(block.timestamp + DELAY);
        vm.prank(admin);
        vault.executeScheduled(raise, bytes32("d"));
        assertEq(vault.delay(), 1 days);

        _propose(address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, 1 days);
        assertEq(vault.vaultVersion(), 20_402);
    }

    /// The same kind of patch without the council's flag takes the normal path: after its 7-day window
    /// it is approved, and the vault still waits its 2-day upgrade floor.
    function test_patchWithoutTheFlagWaitsTheNormalTwoDays() public {
        _propose(address(patch));
        vm.warp(block.timestamp + registry.APPROVAL_DELAY());
        assertTrue(registry.isApproved(address(patch)));
        assertFalse(registry.isUrgent(address(patch)));

        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, 2 days);
        assertEq(vault.vaultVersion(), 20_402);
    }

    /// A vault whose registry predates the fast track (no isUrgent) keeps upgrading the normal way.
    function test_registryWithoutUrgentFlagStillWorks() public {
        OldRegistry old = new OldRegistry(address(genesis));
        EPKVaultFactory f = new EPKVaultFactory(address(genesis), address(old));
        address[] memory g = new address[](2);
        g[0] = guardian;
        g[1] = guardian2;
        vm.prank(admin);
        vault = EPKVault(payable(f.createVault(g, DELAY, recoveryKey, bytes32("old"))));
        vm.prank(admin);
        vault.finalizeSetup();
        old.list(address(patch));

        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, 2 days);
        assertEq(vault.vaultVersion(), 20_402);
    }

    /// A registry that answers unknown calls with nothing at all does not make a release urgent by that.
    function test_emptyAnswerIsNotUrgent() public {
        SilentRegistry silent = new SilentRegistry(address(genesis));
        EPKVaultFactory f = new EPKVaultFactory(address(genesis), address(silent));
        address[] memory g = new address[](2);
        (g[0], g[1]) = (guardian, guardian2);
        vm.startPrank(admin);
        vault = EPKVault(payable(f.createVault(g, DELAY, recoveryKey, bytes32("silent"))));
        vault.finalizeSetup();
        vm.stopPrank();
        silent.list(address(patch));
        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, 2 days); // not after the vault's own hour
        assertEq(vault.vaultVersion(), 20_402);
    }

    function test_guardianCanStillVetoAFastTrackedUpgrade() public {
        _propose(address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));

        bytes memory op = vault.upgradeOperationData(address(patch));
        vm.prank(admin);
        bytes32 id = vault.scheduleUpgrade(address(patch), bytes32(0));
        vm.prank(guardian);
        vault.cancel(id);

        vm.warp(block.timestamp + DELAY);
        vm.prank(admin);
        vm.expectRevert(EPKVault.UnknownOperation.selector);
        vault.executeScheduled(op, bytes32(0));
        assertEq(_impl(), address(genesis));
    }

    function test_nobodyButTheVaultOwnerCanStartTheUpgrade() public {
        _propose(address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        address[3] memory others = [ibiti, council, stranger];
        for (uint256 i = 0; i < 3; i++) {
            vm.prank(others[i]);
            vm.expectRevert(EPKVault.NotAdmin.selector);
            vault.scheduleUpgrade(address(patch), bytes32(0));
        }
    }

    // ---------------------------------------------------------------- public test networks

    /// On BSC Testnet the window is 5 minutes and so is the vault's upgrade wait. An urgent fix takes the
    /// shorter of that wait and the vault's own timelock, so the whole cycle stays about 5 minutes.
    function test_onTestNetworksTheCycleStaysAboutFiveMinutes() public {
        vm.chainId(97);
        _deploy(council);
        assertEq(registry.approvalDelay(), 5 minutes);
        _propose(address(patch));
        vm.prank(council);
        registry.fastTrack(address(patch), address(genesis));
        assertTrue(registry.isApproved(address(patch)));

        (bytes memory op,) = _schedule(address(patch));
        _executeAfter(op, 5 minutes);
        assertEq(vault.vaultVersion(), 20_402);
    }
}
