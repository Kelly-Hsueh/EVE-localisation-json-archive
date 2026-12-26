"""
run.py – Orchestrator for the EVE Online localisation archive pipeline.

Usage:
  python scripts/run.py TQ
  python scripts/run.py SISI
  python scripts/run.py TQ SISI         # process both
  python scripts/run.py TQ --force      # re-download even if hash unchanged

Steps:
  1. fetch     – detect new builds, download changed pickles
  2. snapshot  – copy what the next steps modify (for diffing and rollback)
  3. merge     – export updated JSON files, then re-sync stale "en" fields
  4. changelog – archive the diff and update the changelog index
  5. state     – record the build and hashes, only if all of the above worked

Committing is done by the GitHub Actions workflow, and releasing by
release.py after the push.

If steps 3–5 fail, latest/{server}/ and the changelog index are restored, so
the next run starts from the same point.
"""

import shutil
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

# Make sure sibling scripts are importable regardless of cwd
SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import fetch as fetch_module
import merge as merge_module
import changelog as changelog_module

ROOT = SCRIPTS_DIR.parent
LATEST_DIR = ROOT / "latest"


@contextmanager
def rollback_on_failure(server: str) -> Iterator[Path]:
    """
    Snapshot latest/{server}/ and CHANGELOG_{SERVER}.md, yielding the
    directory holding the old JSON.  Restore both if the block raises.

    A per-build archive file may be left behind; the retry overwrites it.
    """
    latest = LATEST_DIR / server.lower()
    index = ROOT / f"CHANGELOG_{server}.md"

    with tempfile.TemporaryDirectory(prefix="eve_prev_") as tmp:
        old_json_dir = Path(tmp) / server.lower()
        had_latest = latest.exists()
        if had_latest:
            shutil.copytree(latest, old_json_dir)
        old_index = index.read_bytes() if index.exists() else None

        try:
            yield old_json_dir
        except BaseException:  # includes Ctrl+C
            print(f"[{server}] Failed, restoring previous files...",
                  file=sys.stderr)
            shutil.rmtree(latest, ignore_errors=True)
            if had_latest:
                shutil.copytree(old_json_dir, latest)
            if old_index is None:
                index.unlink(missing_ok=True)
            else:
                index.write_bytes(old_index)
            raise


def update_archive(server: str, build: int, changed: dict,
                   old_json_dir: Path) -> None:
    """Merge the new pickles and archive the changelog."""
    # English is merged first so other languages can reference it
    exported = merge_module.export_changed(server, changed)
    print(f"[{server}] Exported {len(exported)} JSON files.")

    # Keep every language's embedded "en" field current, even for languages
    # whose own pickle didn't change this run - otherwise English drift
    # piles up silently until that language's pickle finally changes, and
    # the whole backlog shows up as that language's build.
    if "en" in exported:
        if synced := merge_module.sync_stale_en_fields(server, set(exported)):
            print(f"[{server}] Synced stale 'en' fields for: {synced}")

    _, md, diffs = changelog_module.generate_changelog(
        server, build, list(changed), old_json_dir=old_json_dir)
    if not md:
        print(f"[{server}] No content differences.")
        return

    archive_path = changelog_module.archive_build_changelog(
        server, build, date.today(), md, diffs)
    print(f"[{server}] Archived changelog → {archive_path}")


def process_server(server: str, force: bool = False) -> None:
    """Run the full pipeline for *server*."""
    server = server.upper()
    print(f"\n{'='*60}")
    print(f"  Processing {server}")
    print(f"{'='*60}\n")

    result = fetch_module.fetch_server(server, force=force)
    build, changed = result["build"], result["changed"]

    if changed:
        print(f"[{server}] Changed languages: {list(changed)}")
        with rollback_on_failure(server) as old_json_dir:
            update_archive(server, build, changed, old_json_dir)
            fetch_module.save_state(server, build, result["all_hashes"])
    else:
        # A new build without localisation changes is still recorded
        fetch_module.save_state(server, build, result["all_hashes"])
        print(f"[{server}] No localisation changes detected. Done.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="EVE localisation archive pipeline.")
    parser.add_argument(
        "servers",
        nargs="+",
        choices=["TQ", "SISI", "tq", "sisi"],
        help='Servers to process, e.g. "TQ SISI"',
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download all languages regardless of hash",
    )
    args = parser.parse_args()

    for server in args.servers:
        process_server(server, force=args.force)
