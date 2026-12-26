"""
fetch.py – Download EVE Online localisation pickle files for TQ and SISI.

Flow per server:
  1. GET eveclient_{SERVER}.json → build number
  2. GET eveonline_{build}.txt   → locate resfileindex entry
  3. Download resfileindex        → parse localisation entries
  4. Compare hashes against state/{server}-hashes.json
  5. Download only languages whose hash changed
  6. Return metadata for downstream steps

fetch_server() never writes state.  The caller must call save_state() once
it has successfully processed the result.
"""

import json
import re
import sys
from pathlib import Path

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_BINARY = "https://binaries.eveonline.com"
BASE_RESOURCE = "https://resources.eveonline.com"

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
PICKLES_DIR = ROOT / "pickles"

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "eve-localization-archive/1.0"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get(url: str, timeout: int = 30) -> requests.Response:
    r = SESSION.get(url, timeout=timeout)
    r.raise_for_status()
    return r


def _download_pickle(server: str, lang: str, info: dict) -> Path:
    """Download one language's pickle to pickles/{server}/ and return path."""
    download_url = f"{BASE_RESOURCE}/{info['download_path']}"
    data = _get(download_url, timeout=60).content
    # localization_fsd_{lang}.pickle
    filename = info["resource_path"].split("/")[-1]

    out_dir = PICKLES_DIR / server.lower()
    out_dir.mkdir(parents=True, exist_ok=True)
    pickle_path = out_dir / filename
    pickle_path.write_bytes(data)

    print(f"[{server}] {lang}: saved {len(data):,} bytes → {pickle_path}")
    return pickle_path


# ---------------------------------------------------------------------------
# Build number
# ---------------------------------------------------------------------------


def get_build(server: str) -> int:
    data = _get(f"{BASE_BINARY}/eveclient_{server}.json").json()
    return int(data["build"])


# ---------------------------------------------------------------------------
# resfileindex helpers
# ---------------------------------------------------------------------------


def get_resfileindex_url(build: int) -> str:
    """Parse eveonline_{build}.txt and return the resfileindex URL."""
    text = _get(f"{BASE_BINARY}/eveonline_{build}.txt").text
    for line in text.splitlines():
        if line.startswith("app:/resfileindex.txt"):
            # app:/resfileindex.txt,<download_path>,<hash>,<size1>,<size2>
            parts = line.strip().split(",")
            if len(parts) >= 2:
                return f"{BASE_BINARY}/{parts[1]}"
    raise RuntimeError(
        f"app:/resfileindex.txt entry not found in build manifest {build}")


# Language codes that appear in the resfileindex but are NOT real
# localisations.  "main" is a known internal entry; add others here if they
# appear in future builds.
_NON_LANGUAGE_ENTRIES = frozenset({"main"})


def parse_resfileindex(content: str) -> dict[str, dict]:
    """
    Return a dict keyed by language code, e.g. "zh", with values:
      { "resource_path": str, "download_path": str, "hash": str }

    Entries whose language code is in _NON_LANGUAGE_ENTRIES are skipped with
    a warning.  Any other code is included, so new CCP languages are not
    silently dropped.
    """
    entries = {}
    pattern = re.compile(
        r"res:/localizationfsd/localization_fsd_([a-z\-]+)\.pickle"
        r",([^,]+),([^,]+),",
        re.IGNORECASE,
    )
    for line in content.splitlines():
        if m := pattern.match(line):
            lang = m[1].lower()
            if lang in _NON_LANGUAGE_ENTRIES:
                print(
                    "\033[31m[WARNING] Skipping non-language entry: "
                    f"{lang}\033[0m",
                    file=sys.stderr)
                continue
            entries[lang] = {
                "resource_path":
                f"res:/localizationfsd/localization_fsd_{lang}.pickle",
                "download_path": m[2],
                "hash": m[3],
            }
    return entries


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------


def _hashes_path(server: str) -> Path:
    return STATE_DIR / f"{server.lower()}-hashes.json"


def _build_path(server: str) -> Path:
    return STATE_DIR / f"{server.lower()}-build.txt"


def load_state_hashes(server: str) -> dict[str, str]:
    path = _hashes_path(server)
    return json.loads(path.read_text()) if path.exists() else {}


def load_state_build(server: str) -> int | None:
    path = _build_path(server)
    return int(path.read_text().strip()) if path.exists() else None


def save_state(server: str, build: int, hashes: dict[str, str]) -> None:
    """Record *build* and *hashes* as successfully processed."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _hashes_path(server).write_text(json.dumps(hashes, indent=2))
    _build_path(server).write_text(str(build))


# ---------------------------------------------------------------------------
# Main fetch routine
# ---------------------------------------------------------------------------


def fetch_server(server: str, force: bool = False) -> dict:
    """
    Fetch localisation data for *server* ("TQ" or "SISI").

    Returns:
      {
        "server": str,
        "build": int,
        "changed": { lang: { "pickle_path": Path, "hash": str } },
        "all_hashes": { lang: str },
      }
    """
    server = server.upper()
    print(f"[{server}] Checking build...")
    build = get_build(server)
    print(f"[{server}] Build: {build}")

    prev_hashes = load_state_hashes(server)

    if not force and load_state_build(server) == build:
        print(f"[{server}] Build {build} unchanged, skipping.")
        return {
            "server": server,
            "build": build,
            "changed": {},
            "all_hashes": prev_hashes,
        }

    print(f"[{server}] Fetching resfileindex for build {build}...")
    entries = parse_resfileindex(_get(get_resfileindex_url(build)).text)

    print(f"[{server}] Found {len(entries)} localisation entries.")

    changed = {}
    for lang, info in entries.items():
        new_hash = info["hash"]
        old_hash = prev_hashes.get(lang)

        if not force and old_hash == new_hash:
            print(f"[{server}] {lang}: hash unchanged, skipping.")
            continue

        print(f"[{server}] {lang}: hash changed "
              f"({old_hash} → {new_hash}), downloading...")
        pickle_path = _download_pickle(server, lang, info)
        changed[lang] = {"pickle_path": pickle_path, "hash": new_hash}

    # merge.py needs the en-us pickle on disk as the base text for every
    # other language, even when en-us itself is unchanged.  pickles/ is not
    # persisted between runner runs, so fetch it as a merge dependency.  It
    # is deliberately kept out of `changed` so it isn't reported as a change.
    if changed and "en-us" not in changed and "en-us" in entries:
        print(f"[{server}] en-us: hash unchanged, but downloading anyway "
              "(required as merge base for other changed languages)...")
        _download_pickle(server, "en-us", entries["en-us"])

    return {
        "server": server,
        "build": build,
        "changed": changed,
        "all_hashes": {lang: info["hash"]
                       for lang, info in entries.items()},
    }


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Download changed EVE localisation pickles "
        "(does not update state/).")
    parser.add_argument("server", choices=["TQ", "SISI", "tq", "sisi"])
    parser.add_argument("--force",
                        action="store_true",
                        help="Re-download all regardless of hash")
    args = parser.parse_args()

    result = fetch_server(args.server.upper(), force=args.force)
    print(
        json.dumps(
            {k: v
             for k, v in result.items() if k != "changed"},
            indent=2,
        ))
    if result["changed"]:
        print(
            "\033[32m[SUCCESS] Changed languages: "
            f"{list(result['changed'])}\033[0m",
            file=sys.stderr)
    else:
        print("\033[33m[NOTICE] No languages changed.\033[0m", file=sys.stderr)
