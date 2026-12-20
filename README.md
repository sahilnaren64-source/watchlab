# watchlab

**Read balances of public addresses. No seed phrases, no private keys, no signing, no derivation.**

![CI](https://github.com/simomistralii/watchlab/actions/workflows/ci.yml/badge.svg)

`watchlab` takes one or more public addresses for Bitcoin, Ethereum and Solana,
checks each one against its chain's own rules, and reads its balance from public
endpoints, read-only. There is a CLI that prints a small table and a library API
underneath it.

That is the whole tool. It cannot spend, sign, sweep or derive. If you paste
anything key-shaped, it refuses and says why, before any network call.

> A tool that takes a mnemonic, derives the addresses and then looks up their
> balances is the shape of a wallet drainer, however it is written. watchlab is
> deliberately not that: addresses in, balances out, nothing else.

## What it will not do

- No seed phrases. 12, 15, 18, 21 and 24 word input is refused, not parsed.
- No private keys: no WIF, no raw 64-character hex, no encrypted keystore.
- No extended keys: `xprv`/`xpub` and the `y`, `z`, `t`, `u`, `v` variants are
  refused too, because deriving from them is the same act with extra steps.
- No signing, no transactions, no wallet files, no address generation.
- No price conversion. A balance is not a value in money, and this tool does not
  pretend to know what a coin is worth.
- No accounts, no tracking, no telemetry. It sees only the addresses you pass it.
- No testnet. Testnet and regtest addresses are refused with a message rather
  than looked up on mainnet.

## What it cannot promise

- A public endpoint can be stale, wrong, or behind. A balance is what one
  endpoint said at one moment.
- A failed lookup is an error, never a zero. If every provider fails you get
  exit code 1 and the reason, because a fake zero is worse than no answer.
- Solana addresses have no checksum, so a mistyped Solana address is still a
  valid address. Bitcoin and Ethereum are checksummed and typos are caught.

## Install

```
pip install watchlab
```

No runtime dependencies. Python 3.10 or newer.

## Quick start

```console
$ watchlab --version
watchlab 0.1.0
```

Every Bitcoin address kind, an Ethereum address and a Solana key:

```console
$ watchlab validate 1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA 37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0 0x9858EfFD232B4033E47d90003D41EC34EcaEda94 HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk
STATUS  CHAIN     KIND     ADDRESS
ok      bitcoin   p2pkh    1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA
ok      bitcoin   p2sh     37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf
ok      bitcoin   p2wpkh   bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu
ok      bitcoin   p2tr     bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0
ok      ethereum  account  0x9858EfFD232B4033E47d90003D41EC34EcaEda94
ok      solana    ed25519  HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk
```

Anything key-shaped is refused before validation and before any network call.
The input is not echoed back, so it does not land in your scrollback:

```console
$ watchlab validate "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"
STATUS   CHAIN  KIND  ADDRESS
refused  -      -     Refused: this looks like a 12-word seed phrase. watchlab only reads balances of public addresses. It never accepts seed phrases, private keys or extended keys, and nothing was sent anywhere.
```

The endpoints each chain uses:

```console
$ watchlab providers
CHAIN     PROVIDER        ENDPOINT
bitcoin   blockstream     https://blockstream.info/api
bitcoin   mempool.space   https://mempool.space/api
ethereum  publicnode      https://ethereum-rpc.publicnode.com
ethereum  cloudflare-eth  https://cloudflare-eth.com
solana    solana-mainnet  https://api.mainnet-beta.solana.com
```

## Reading balances

```text
$ watchlab 1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045 HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk
CHAIN     KIND     ADDRESS                                       BALANCE                   PROVIDER
bitcoin   p2pkh    1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa            57.88500744 BTC           blockstream
ethereum  account  0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045    5.974594554434635565 ETH  publicnode
solana    ed25519  HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk  2.601258151 SOL           solana-mainnet
```

That output is from a real run; your numbers will differ. The note about public
endpoints goes to stderr, so the table on stdout stays easy to parse.

Options:

| Flag | Meaning |
| --- | --- |
| `--file PATH` | append a UTF-8 watchlist after positional addresses for balance or validate. Use `--file -` or a bare `-` for standard input. |
| `--json` | machine-readable output |
| `--chain {bitcoin,ethereum,solana}` | require a chain instead of detecting it |
| `--provider NAME` | use only one provider (see `watchlab providers`) |
| `--timeout SECONDS` | per-request timeout, default 10 |
| `--retries N` | retries for transient failures, default 2 |
| `--cache-ttl SECONDS` | reuse a balance for this long, default 60 |
| `--no-cache` | ignore and do not fill the cache |

Use one public address per line. Blank lines and lines starting with `#` after
trimming whitespace are skipped. For example, `watchlab validate --file watchlist.txt`
checks a file offline. Refused lines are never printed.

The JSON output from `watchlab --json` and `watchlab validate --json` follows the
[JSON Schema](docs/schema.json).

Exit codes: `0` every address produced a balance, `1` something was refused,
invalid or unavailable, `2` usage error.

Use `watchlab balance --quiet ADDRESS` to suppress the public-endpoint note on stderr.

## Library

```python
from watchlab import Client, InvalidAddress, KeyMaterialRefused

client = Client()
balance = client.balance("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")
print(balance.amount, balance.unit)      # 5788500744 BTC
print(balance.formatted)                 # 57.88500744

for item in client.balances(["0x9858EfFD232B4033E47d90003D41EC34EcaEda94", "nope"]):
    print(item.ok, item.error or item.balance.formatted)
```

The client raises `KeyMaterialRefused` for key-shaped input, `InvalidAddress`
for a bad address and `BalanceUnavailable` when every provider fails. The batch
form returns a `Lookup` per input instead of raising, so one bad row does not
sink the table.

## Address validation

| Chain | Accepted |
| --- | --- |
| Bitcoin | P2PKH and P2SH (Base58Check), P2WPKH and P2WSH (bech32), P2TR (bech32m) |
| Ethereum | 40 hex characters, EIP-55 checksum verified when mixed case |
| Solana | Base58 of exactly 32 bytes |

The details, including which witness versions are refused and why the checksum
constant has to match the version, are in [docs/addresses.md](docs/addresses.md).

## Providers

| Chain | Providers |
| --- | --- |
| Bitcoin | Blockstream Esplora, mempool.space |
| Ethereum | publicnode JSON-RPC, Cloudflare JSON-RPC |
| Solana | Solana mainnet-beta JSON-RPC |

Requests are spaced at least one second apart per host, time out after 10
seconds, retry transient failures twice, and honour a short `Retry-After`
instead of looping. A balance is cached for 60 seconds. All of that, plus how
each failure is reported, is in [docs/providers.md](docs/providers.md).

## Tests

```
pip install -e ".[dev]"
pytest
```

The suite makes no network calls: every provider is tested against responses
recorded from the real endpoints, and an autouse fixture blocks
`socket.connect`, so a test that reaches for the network fails rather than
passing slowly. CI runs ruff, mypy in strict mode, pytest with branch coverage,
a build, `twine check`, and a wheel install in a clean venv that must answer
`watchlab --version`, validate an address and list providers offline.

The README's console blocks are executed by `tests/test_readme.py` and compared
byte for byte, so the documentation cannot drift from the tool.

## Design

[docs/architecture.md](docs/architecture.md) covers the layers, the injectable
transport and clock, and why the package has no runtime dependencies.

## License

MIT. See [LICENSE](LICENSE).
