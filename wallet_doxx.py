#!/usr/bin/env python3
"""Wallet → Twitter handle lookup using web3.bio, Neynar, and ENS."""

import asyncio
import aiohttp
import csv
import json
import sys
import os
from typing import Optional

# --- Config ---
NEYNAR_API_KEY = os.getenv("NEYNAR_API_KEY", "")
ETH_RPC_URL = "https://eth.llamarpc.com"
WEB3BIO_BASE = "https://api.web3.bio/profile"
NEYNAR_BASE = "https://api.neynar.com/v2/farcaster/user/bulk-by-address"

# ENS public resolver and reverse registrar
ENS_REVERSE_REGISTRAR = "0x231b0Ee14048e9dCcD1d247744d114a4EB5E8E63"


async def lookup_web3bio(session: aiohttp.ClientSession, address: str) -> dict:
    """Web3.bio: aggregates ENS + Farcaster + Lens. Returns twitter + all identities found."""
    try:
        async with session.get(f"{WEB3BIO_BASE}/{address}", timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status != 200:
                return {}
            data = await resp.json()
            if not data:
                return {}

            result = {"source": "web3.bio", "profiles": []}
            for profile in data:
                identity = profile.get("identity", "")
                platform = profile.get("platform", "")
                display = profile.get("displayName", "")
                result["profiles"].append(f"{platform}:{identity}")

                # Look for twitter in social links
                links = profile.get("links", {})
                twitter = links.get("twitter", {})
                if twitter and twitter.get("handle"):
                    result["twitter"] = twitter["handle"]
                    return result

                # Also check header/description for @handles as fallback
                description = profile.get("description", "") or ""
                if "twitter.com/" in description or "x.com/" in description:
                    for part in description.split():
                        if "twitter.com/" in part or "x.com/" in part:
                            handle = part.rstrip("/").split("/")[-1]
                            if handle:
                                result["twitter"] = handle
                                return result

            return result
    except Exception as e:
        return {"error": str(e)}


async def lookup_neynar(session: aiohttp.ClientSession, addresses: list[str]) -> dict:
    """Neynar: batch lookup Farcaster profiles by ETH addresses."""
    if not NEYNAR_API_KEY:
        return {}

    try:
        params = {"addresses": ",".join(addresses)}
        headers = {"accept": "application/json", "x-api-key": NEYNAR_API_KEY}
        async with session.get(NEYNAR_BASE, params=params, headers=headers,
                               timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                return {}
            data = await resp.json()

            results = {}
            for addr_key, users in data.items():
                addr_lower = addr_key.lower()
                if not users:
                    continue
                for user in users:
                    username = user.get("username", "")
                    display = user.get("display_name", "")
                    verified = user.get("verified_accounts", [])
                    for acct in verified:
                        if acct.get("platform") == "x":
                            results[addr_lower] = {
                                "twitter": acct.get("username", ""),
                                "farcaster": username,
                                "source": "neynar"
                            }
                            break
                    if addr_lower not in results and username:
                        results[addr_lower] = {
                            "farcaster": username,
                            "display": display,
                            "source": "neynar"
                        }
            return results
    except Exception as e:
        return {"error": str(e)}


async def lookup_ens_twitter(session: aiohttp.ClientSession, address: str) -> dict:
    """ENS: reverse resolve address → name, then check com.twitter text record."""
    try:
        # Step 1: Reverse resolve via ENS universal resolver
        # Using the universal resolver at 0xce01f8eee7E479C928F8919abD53E553a36CeF67
        addr_clean = address.lower().replace("0x", "")
        reverse_name = f"{addr_clean}.addr.reverse"

        # Use the name() call on universal resolver
        # We'll use a simpler approach - the ENS metadata API
        async with session.get(
            f"https://metadata.ens.domains/mainnet/avatar/{address}",
            timeout=aiohttp.ClientTimeout(total=5),
            allow_redirects=False
        ) as resp:
            pass  # Just checking if ENS exists

        # Try ENS app API for reverse lookup
        async with session.get(
            f"https://api.ensideas.com/ens/resolve/{address}",
            timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                ens_name = data.get("name")
                if ens_name and ens_name != address.lower():
                    # Now try to get twitter text record via web3.bio using ENS name
                    async with session.get(
                        f"{WEB3BIO_BASE}/{ens_name}",
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as resp2:
                        if resp2.status == 200:
                            profiles = await resp2.json()
                            for profile in (profiles or []):
                                links = profile.get("links", {})
                                twitter = links.get("twitter", {})
                                if twitter and twitter.get("handle"):
                                    return {
                                        "twitter": twitter["handle"],
                                        "ens": ens_name,
                                        "source": "ens"
                                    }
                    return {"ens": ens_name, "source": "ens"}
        return {}
    except Exception:
        return {}


async def process_address(session: aiohttp.ClientSession, address: str, neynar_results: dict) -> dict:
    """Run the full pipeline for a single address."""
    addr_lower = address.lower()
    result = {"address": address, "twitter": "", "source": "", "other_profiles": ""}

    # 1. Web3.bio
    w3b = await lookup_web3bio(session, address)
    if w3b.get("twitter"):
        result["twitter"] = w3b["twitter"]
        result["source"] = "web3.bio"
        result["other_profiles"] = "; ".join(w3b.get("profiles", []))
        return result

    # 2. Neynar (from batch results)
    neynar = neynar_results.get(addr_lower, {})
    if neynar.get("twitter"):
        result["twitter"] = neynar["twitter"]
        result["source"] = "neynar"
        result["other_profiles"] = f"farcaster:{neynar.get('farcaster', '')}"
        return result

    # 3. ENS fallback
    ens = await lookup_ens_twitter(session, address)
    if ens.get("twitter"):
        result["twitter"] = ens["twitter"]
        result["source"] = "ens"
        result["other_profiles"] = f"ens:{ens.get('ens', '')}"
        return result

    # Collect whatever we found even without twitter
    profiles = []
    if w3b.get("profiles"):
        profiles.extend(w3b["profiles"])
    if neynar.get("farcaster"):
        profiles.append(f"farcaster:{neynar['farcaster']}")
    if ens.get("ens"):
        profiles.append(f"ens:{ens['ens']}")
    result["other_profiles"] = "; ".join(profiles)

    return result


async def main(addresses: list[str]):
    print(f"\nLooking up {len(addresses)} addresses...\n")

    async with aiohttp.ClientSession() as session:
        # Batch Neynar lookup first (up to 350 addresses per call)
        neynar_results = {}
        if NEYNAR_API_KEY:
            for i in range(0, len(addresses), 350):
                batch = addresses[i:i+350]
                batch_result = await lookup_neynar(session, batch)
                if isinstance(batch_result, dict) and "error" not in batch_result:
                    neynar_results.update(batch_result)
            print(f"Neynar: found {len(neynar_results)} Farcaster profiles")
        else:
            print("Neynar: skipped (no NEYNAR_API_KEY set)")

        # Process each address through the pipeline
        # Rate limit web3.bio to ~5 concurrent
        sem = asyncio.Semaphore(5)

        async def limited(addr):
            async with sem:
                return await process_address(session, addr, neynar_results)

        tasks = [limited(addr) for addr in addresses]
        results = await asyncio.gather(*tasks)

    # Output
    found = sum(1 for r in results if r["twitter"])
    partial = sum(1 for r in results if not r["twitter"] and r["other_profiles"])
    print(f"\nResults: {found}/{len(addresses)} Twitter handles found, {partial} with other profiles\n")

    print(f"{'ADDRESS':<44} {'TWITTER':<20} {'SOURCE':<10} {'OTHER PROFILES'}")
    print("-" * 120)
    for r in results:
        tw = f"@{r['twitter']}" if r["twitter"] else "-"
        print(f"{r['address']:<44} {tw:<20} {r['source']:<10} {r['other_profiles']}")

    # Save CSV
    outfile = "wallet_doxx_results.csv"
    with open(outfile, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["address", "twitter", "source", "other_profiles"])
        writer.writeheader()
        writer.writerows(results)
    print(f"\nSaved to {outfile}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        # Addresses as CLI args
        addresses = sys.argv[1:]
    else:
        # Read from stdin (one per line)
        print("Paste wallet addresses (one per line), then Ctrl+D:")
        addresses = [line.strip() for line in sys.stdin if line.strip()]

    addresses = [a for a in addresses if a.startswith("0x")]
    if not addresses:
        print("No valid addresses provided.")
        sys.exit(1)

    asyncio.run(main(addresses))
