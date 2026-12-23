// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";

import {EPKVault} from "../../../contracts/v2/EPKVault.sol";
import {DexGuard} from "../../../contracts/v2/guards/DexGuard.sol";
import {GuardBase} from "./GuardBase.sol";
import {MockV2Router, MockV3Router} from "./GuardMocks.sol";

/// There and back in one batch. The vault charges the net outflow of a batch, so round trips cost the daily limit only
/// their loss: with a pool just inside the slippage limit a stolen key could burn the whole limit instead of about 1 %
/// of it. DexGuard refuses to buy back what the same batch has sold; one way, every trade is charged in full.
contract DexGuardRoundTripTest is GuardBase {
    function setUp() public {
        _deployMarket();
        _setFairRates(9_901); // the attacker's pool: just inside the guard's 1 %
        _deployGuard();
        _deployVault();
        _setUpVault(address(guard));
        usdt.mint(address(vault), 900_000e6); // 1,000,000 in the vault, 100,000 a day may leave
    }

    function _in(address a, address b, uint256 x) internal view returns (EPKVault.Call memory) {
        return EPKVault.Call(
            address(v2), 0,
            abi.encodeCall(MockV2Router.swapExactTokensForTokens, (x, guard.minimumOut(a, b, x), _path(a, b), address(vault), _now() + 60))
        );
    }

    function _approve(address token, uint256 x) internal view returns (EPKVault.Call memory) {
        return EPKVault.Call(token, 0, abi.encodeCall(IERC20.approve, (address(v2), x)));
    }

    function _batch(EPKVault.Call memory x, EPKVault.Call memory y) internal view returns (EPKVault.Call[] memory c) {
        c = new EPKVault.Call[](8);
        address[3] memory t = [address(usdt), address(wbnb), address(cake)];
        for (uint256 i = 0; i < 3; i++) {
            c[i] = _approve(t[i], type(uint256).max);
            c[5 + i] = _approve(t[i], 0);
        }
        (c[3], c[4]) = (x, y);
    }

    function _worth() internal view returns (uint256) {
        return usdt.balanceOf(address(vault)) + (wbnb.balanceOf(address(vault)) + address(vault).balance) * 600 / 1e12
            + cake.balanceOf(address(vault)) * 2 / 1e12;
    }

    function _refuses(EPKVault.Call[] memory c, address asset) internal {
        _execFails(pid, OP_PK, c, abi.encodeWithSelector(DexGuard.BuysBackWhatItSold.selector, asset));
    }

    function test_thereAndBackIsRefused() public {
        _refuses(_batch(_in(address(usdt), address(wbnb), 50_000e6), _in(address(wbnb), address(usdt), 80e18)), address(usdt));
        // also over a third token
        EPKVault.Call[] memory c = _batch(_in(address(usdt), address(cake), 50_000e6), _in(address(cake), address(wbnb), 20_000e18));
        c[2] = _in(address(wbnb), address(usdt), 60e18);
        _refuses(_sorted(c), address(usdt));
        // and within one path
        uint256 min = guard.minimumOut(address(usdt), address(usdt), 50_000e6);
        bytes memory loop = abi.encodeCall(
            MockV2Router.swapExactTokensForTokens,
            (50_000e6, min, _path3(address(usdt), address(wbnb), address(usdt)), address(vault), _now() + 60)
        );
        _refuses(_approveSwap(address(usdt), address(v2), 50_000e6, 0, loop), address(usdt));
    }

    /// Moves the third swap behind the other two (approvals first).
    function _sorted(EPKVault.Call[] memory c) internal view returns (EPKVault.Call[] memory d) {
        d = new EPKVault.Call[](8);
        d[0] = c[0];
        d[1] = c[1];
        d[2] = _approve(address(cake), type(uint256).max);
        d[3] = c[3];
        d[4] = c[4];
        d[5] = c[2];
        d[6] = c[5];
        d[7] = c[6];
    }

    /// The native coin and its wrapped token are one asset: selling WBNB and buying BNB is a way back too.
    function test_nativeAndWrappedCountAsOne() public {
        uint256 min = guard.minimumOut(address(usdt), address(wbnb), 6_000e6);
        EPKVault.Call memory buyNative = EPKVault.Call(
            address(v2), 0,
            abi.encodeCall(MockV2Router.swapExactTokensForETH, (6_000e6, min, _path(address(usdt), address(wbnb)), address(vault), _now() + 60))
        );
        _refuses(_batch(_in(address(wbnb), address(usdt), 10e18), buyNative), address(0));

        uint256 minUsd = guard.minimumOut(address(wbnb), address(usdt), 5 ether);
        EPKVault.Call memory sellNative = EPKVault.Call(
            address(v2), 5 ether,
            abi.encodeCall(MockV2Router.swapExactETHForTokens, (minUsd, _path(address(wbnb), address(usdt)), address(vault), _now() + 60))
        );
        _refuses(_batch(sellNative, _in(address(usdt), address(wbnb), 2_900e6)), address(wbnb));
    }

    /// V3 and V2 share the same record.
    function test_aDifferentRouterDoesNotHelp() public {
        EPKVault.Call memory back = EPKVault.Call(
            address(v3), 0,
            abi.encodeCall(
                MockV3Router.exactInputSingle,
                (MockV3Router.ExactInputSingleParams(
                        address(wbnb), address(usdt), 500, address(vault), _now() + 60, 10e18,
                        guard.minimumOut(address(wbnb), address(usdt), 10e18), 0
                    ))
            )
        );
        _refuses(_batch(_in(address(usdt), address(wbnb), 50_000e6), back), address(usdt));
    }

    /// The honest ways to combine swaps still work: a chain, and buying one thing with two others.
    function test_chainsAndBasketsStillWork() public {
        _exec(pid, OP_PK, _batch(_in(address(usdt), address(wbnb), 6_000e6), _in(address(wbnb), address(cake), 5e18)));
        _exec(pid, OP_PK, _batch(_in(address(usdt), address(cake), 6_000e6), _in(address(wbnb), address(cake), 5e18)));
        // and the other way round in the next batch: charged in full against the other asset's limit
        uint256 left = vault.availableToSpend(address(wbnb));
        _exec(pid, OP_PK, _batch(_in(address(wbnb), address(usdt), 3e18), _in(address(cake), address(usdt), 100e18)));
        assertEq(vault.availableToSpend(address(wbnb)), left - 3e18);
    }

    /// What a stolen trading key can burn until the USDT limit is used up: about 1 % of the limit, not all of it.
    function test_lossUntilTheLimitIsUsedUp() public {
        uint256 before = _worth();
        uint256 trades;
        while (vault.availableToSpend(address(usdt)) >= 50_000e6) {
            _exec(pid, OP_PK, _approveSwap(address(usdt), address(v2), 50_000e6, 0, _in(address(usdt), address(wbnb), 50_000e6).data));
            trades++;
        }
        assertEq(trades, 2);
        assertLt(before - _worth(), 1_000e6); // under 1,000 of the 100,000 limit
    }
}
