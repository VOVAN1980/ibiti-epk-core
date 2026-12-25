// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import {IEPKRegistry, IVersionedVault} from "./IEPK.sol";
import {EPKChains} from "./EPKChains.sol";

/// @title EPK Registry — catalogue of reviewed EPKVault implementations
/// @notice Lists the implementation versions that vaults MAY opt into. The registry cannot upgrade,
///         pause or touch any vault: every vault decides for itself (admin + timelock + guardian veto).
///         A vault's registry is fixed at creation and cannot be swapped.
///         A new release becomes usable only `approvalDelay()` after it is proposed (7 days; minutes
///         on public test networks, see EPKChains), so the public can inspect it first; a release can be
///         revoked instantly (blocks future opt-ins only).
///         Fast track for urgent security fixes: a security council (a multisig, fixed at
///         creation; none = no fast track) may make an already-proposed PATCH release usable at once. The
///         owner key alone cannot skip the window, the council alone cannot list code, and every vault
///         still opts in itself; from vault release 2.4.0 it waits only its own timelock for such a fix
///         (1 hour minimum on mainnets), and its guardians can veto. The council may also revoke a
///         release instantly.
contract EPKRegistry is IEPKRegistry {
    struct Release {
        uint64 version; // read from the implementation's own vaultVersion(); 0 = not listed
        uint64 activeAt; // NEVER once it is revoked inside its public window
        bool revoked;
        bytes32 codehash; // pinned at proposal time
    }

    uint256 public constant APPROVAL_DELAY = 7 days;
    /// @notice Release window on public test networks only (EPKChains.isTestChain).
    uint256 public constant TEST_APPROVAL_DELAY = 5 minutes;
    /// @notice Largest version jump per release (one major version), so the version space cannot be
    ///         exhausted by a single malicious proposal.
    uint64 public constant MAX_VERSION_STEP = 10_000;
    /// @dev `activeAt` of a release revoked before its public window ended: it never had one.
    uint64 internal constant NEVER = type(uint64).max;

    /// @notice Security council (a multisig, held apart from the owner key); address(0) = no fast track.
    ///         Fixed at creation. Never the owner: one key must not both list code and flag it urgent.
    address public immutable council;
    address public owner;
    address public pendingOwner;
    /// @notice The version of the first release; nothing older is ever listed here.
    uint64 public immutable genesisVersion;
    /// @notice The highest version listed so far, revoked ones included, and its release.
    uint64 public latestVersion;
    address public latestRelease;
    mapping(address => Release) public releases;
    /// @notice The release that holds a version number. One revoked inside its public window gives the number back, so
    ///         a junk listing (a stolen owner key) cannot use up the numbers an honest fix needs. A number that a vault
    ///         may be running is never given to other code.
    mapping(uint64 => address) public releaseOf;
    address[] private _all;
    /// @notice Releases the security council fast-tracked as urgent fixes: from vault release 2.4.0 a vault
    ///         installs them after its own timelock (1 hour minimum on mainnets) instead of the 2-day upgrade wait.
    mapping(address => bool) public override isUrgent;

    event ReleaseProposed(address indexed implementation, uint64 version, uint64 activeAt, bytes32 codehash);
    event ReleaseRevoked(address indexed implementation, uint64 version);
    event ReleaseFastTracked(address indexed implementation, uint64 version);
    event OwnershipTransferStarted(address indexed owner, address indexed pendingOwner);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error NotOwner();
    error NotPendingOwner();
    error ZeroAddress();
    error NoCode(address implementation);
    error DelegatedCode(address implementation);
    error NotAVault(address implementation);
    error VersionTooOld(uint64 genesis, uint64 proposed);
    error VersionTaken(uint64 version, address holder);
    error VersionStepTooLarge(uint64 latest, uint64 proposed);
    error AlreadyListed(address implementation);
    error UnknownRelease(address implementation);
    error NotCouncil();
    error NotOwnerOrCouncil();
    error NotPending(address implementation);
    error NotAPatch(uint64 base, uint64 version);
    error BaseNotReviewed(address base);
    error CouncilIsOwner(address account);

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    /// @param genesisImplementation the first implementation, listed immediately (nobody uses the
    ///        registry before it exists, so there is nothing to protect with a delay yet).
    /// @param council_ the security council allowed to fast-track patch releases; address(0) = none. It must
    ///        differ from the owner, now and after every ownership transfer.
    // slither-disable-start missing-zero-check
    // missing-zero-check: council_ = 0 is a valid setting (no council, no fast track).
    constructor(address owner_, address genesisImplementation, address council_) {
        if (owner_ == address(0)) revert ZeroAddress();
        if (owner_ == council_) revert CouncilIsOwner(owner_);
        council = council_;
        owner = owner_;
        emit OwnershipTransferred(address(0), owner_);
        genesisVersion = _list(genesisImplementation, uint64(block.timestamp), true);
    }
    // slither-disable-end missing-zero-check

    /// @notice List a release; usable after `approvalDelay()`. Versions need not arrive in order: an urgent 2.4.2 can
    ///         be listed while 2.5.0 is still in its public window. (A vault only ever moves to a higher version.)
    function proposeRelease(address implementation) external onlyOwner {
        _list(implementation, uint64(block.timestamp + approvalDelay()), false);
    }

    /// @notice Time between proposing a release and vaults being able to run it.
    function approvalDelay() public view returns (uint256) {
        return EPKChains.isTestChain() ? TEST_APPROVAL_DELAY : APPROVAL_DELAY;
    }

    // slither-disable-start timestamp
    // timestamp: was the 7-day window over? A few seconds of validator skew are irrelevant.
    /// @notice Blocks future opt-ins to a release (vaults already running it are not touched). The owner
    ///         or the security council may revoke, e.g. a release proposed with a stolen owner key.
    function revokeRelease(address implementation) external {
        if (msg.sender != owner && (msg.sender != council || council == address(0))) revert NotOwnerOrCouncil();
        Release storage r = releases[implementation];
        if (r.version == 0) revert UnknownRelease(implementation);
        // revoked inside its window: it can never serve as the reviewed base of a patch
        if (!r.revoked && block.timestamp < r.activeAt) r.activeAt = NEVER;
        r.revoked = true;
        emit ReleaseRevoked(implementation, r.version);
    }
    // slither-disable-end timestamp

    // slither-disable-start timestamp
    // timestamp: the release window is 7 days; a few seconds of validator skew are irrelevant.
    /// @notice Security council only: make an already-proposed, not yet usable PATCH release usable now, skipping the
    ///         public window. `base` is the release it patches: a lower version of the same major.minor that has itself
    ///         been through the window (or was fast-tracked), so a patch can never carry a minor or major release that
    ///         skipped its own. The base may have been revoked since, e.g. because of the very flaw this patch fixes.
    ///         Vaults still opt in themselves through their own upgrade wait, which guardians can veto.
    function fastTrack(address implementation, address base) external {
        if (msg.sender != council || council == address(0)) revert NotCouncil();
        Release storage r = releases[implementation];
        if (r.version == 0) revert UnknownRelease(implementation);
        if (r.revoked || block.timestamp >= r.activeAt) revert NotPending(implementation);
        Release storage b = releases[base];
        if (b.version == 0 || block.timestamp < b.activeAt) revert BaseNotReviewed(base);
        if (r.version / 100 != b.version / 100 || r.version <= b.version) revert NotAPatch(b.version, r.version);
        r.activeAt = uint64(block.timestamp);
        isUrgent[implementation] = true;
        emit ReleaseFastTracked(implementation, r.version);
    }
    // slither-disable-end timestamp

    // slither-disable-start timestamp,incorrect-equality
    // timestamp: the approval delay is 7 days; a few seconds of validator skew are irrelevant.
    // incorrect-equality: the strict comparisons are intentional — `version != 0` is the "listed"
    // sentinel and `codehash ==` is the pin that must match exactly.
    /// @notice True if a vault may run / upgrade to `implementation` right now.
    function isApproved(address implementation) external view override returns (bool) {
        Release memory r = releases[implementation];
        return r.version != 0 && block.timestamp >= r.activeAt && !r.revoked
            && implementation.codehash == r.codehash;
    }
    // slither-disable-end timestamp,incorrect-equality

    function versionOf(address implementation) external view override returns (uint64) {
        return releases[implementation].version;
    }

    /// @notice Starts a two-step ownership transfer (the new owner must accept). The security council can
    ///         never become the owner.
    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        if (newOwner == council) revert CouncilIsOwner(newOwner);
        pendingOwner = newOwner;
        emit OwnershipTransferStarted(owner, newOwner);
    }

    function acceptOwnership() external {
        if (msg.sender != pendingOwner) revert NotPendingOwner();
        emit OwnershipTransferred(owner, msg.sender);
        owner = msg.sender;
        pendingOwner = address(0);
    }

    // slither-disable-start timestamp
    // timestamp: false positive — only the "listed" sentinel (`version`) is compared; Slither taints
    // the whole Release struct because it also stores `activeAt`.
    function _list(address implementation, uint64 activeAt, bool genesis) internal returns (uint64 version) {
        bytes memory code = implementation.code;
        if (code.length == 0) revert NoCode(implementation);
        // EIP-7702 delegated accounts (0xEF0100…) can change "their" code at any time
        if (code[0] == 0xEF) revert DelegatedCode(implementation);
        if (releases[implementation].version != 0) revert AlreadyListed(implementation);

        try IVersionedVault(implementation).vaultVersion() returns (uint64 v) {
            version = v;
        } catch {
            revert NotAVault(implementation);
        }
        if (version == 0) revert NotAVault(implementation);
        if (!genesis) _requireFreeVersion(version);

        bytes32 codehash = implementation.codehash;
        releases[implementation] =
            Release({version: version, activeAt: activeAt, revoked: false, codehash: codehash});
        releaseOf[version] = implementation;
        _all.push(implementation);
        if (version >= latestVersion) {
            latestVersion = version;
            latestRelease = implementation;
        }
        emit ReleaseProposed(implementation, version, activeAt, codehash);
    }

    /// @notice Every release ever listed, oldest first: check `isApproved` and `versionOf` for each.
    function allReleases() external view returns (address[] memory) {
        return _all;
    }

    /// @dev Newer than the first release, not absurdly far ahead, and not taken by a release that ever was usable or
    ///      still may be.
    function _requireFreeVersion(uint64 version) internal view {
        if (version <= genesisVersion) revert VersionTooOld(genesisVersion, version);
        if (version > latestVersion && version - latestVersion > MAX_VERSION_STEP) {
            revert VersionStepTooLarge(latestVersion, version);
        }
        address holder = releaseOf[version];
        if (holder != address(0) && releases[holder].activeAt != NEVER) revert VersionTaken(version, holder);
    }
    // slither-disable-end timestamp
}
