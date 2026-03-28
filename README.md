# wallet-doxx

Resolve Ethereum wallet addresses to Twitter/X handles using free APIs.

## Pipeline

Lookups run in order, stopping at the first Twitter hit:

1. **[web3.bio](https://web3.bio)** — aggregates ENS, Farcaster, Lens (no API key needed)
2. **[Neynar](https://neynar.com)** — Farcaster profiles with linked X accounts (free tier, API key required)
3. **ENS reverse lookup** — resolves `.eth` name → `com.twitter` text record (no API key needed)

## Install

```bash
pip install aiohttp
```

## Usage

```bash
# Pass addresses as arguments
python wallet_doxx.py 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045

# Or pipe from a file (one address per line)
cat addresses.txt | python wallet_doxx.py
```

### With Neynar (optional, improves coverage)

```bash
export NEYNAR_API_KEY="your-key-here"
python wallet_doxx.py 0xabc... 0xdef...
```

Get a free Neynar API key at [neynar.com](https://neynar.com).

## Output

Results print to terminal and save to `wallet_doxx_results.csv`:

```
address,twitter,source,other_profiles
0xd8dA...,vitalikbuterin,web3.bio,ens:vitalik.eth
0xabc...,,,"farcaster:someuser"
```

## Benchmarks

Tested on 500 Ostium Protocol trader wallets:
- **33/500** Twitter handles found (6.6%)
- **341/500** had some on-chain identity (ENS, Farcaster, Lens)
- Sources: web3.bio (26), neynar (5), ens (2)
