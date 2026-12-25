# Release fixtures

Creation code of the contracts exactly as they were deployed, used by `test/v2/EPKVault.upgrade240.t.sol` to
upgrade a real older vault instead of a stand-in compiled from today's source.

| File | Release | Proof |
|---|---|---|
| `EPKVault-2.4.0.creation.hex` (28,532 bytes) | tag `v2.4.0-testnet` | equals the input of the deployment transactions on BSC Testnet (`0x1d288b7aca8f325f0cc30610aad8575dbb09f7a7cda88f5c6bfd6cbd8d10d149`) and opBNB Testnet (`0x2f88c15642546dbf92677232aabac5f79b064582c59244262fcaa98d9ba91554`) |
| `EPKRegistry-2.4.0.creation.hex` (3,926 bytes) | tag `v2.4.0-testnet` | the input of `0x05e8067b2aaa06f124765bf901c8aa835da7f980b98717b4d62835c8fd9137eb` on BSC Testnet is this code followed by the constructor arguments |
| `EPKVault-2.4.1.creation.hex` (28,511 bytes), `EPKRegistry-2.4.1.creation.hex` (4,260 bytes) | tag `v2.4.1-testnet` | their keccak256 hashes are the ones recorded in `deployments/release-2.4.1.json`; the code on both test networks was compared with that build |

To rebuild one: check out the tag into an empty folder, run `forge build contracts/v2`, and take
`bytecode.object` from `out/<Contract>.sol/<Contract>.json`.
