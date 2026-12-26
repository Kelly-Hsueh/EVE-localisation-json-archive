"""
release.py – Publish the GitHub Release for a server's newest changelog build.

Everything needed is read from committed files, so this is idempotent: it
does nothing if the release already exists, and a later run can complete a
release that previously failed.  Run it AFTER commit+push.

  CHANGELOG_{SERVER}.md           → newest build and its changelog file
  changelog/{server}/…/{build}.md → release body, changed languages, asset
  latest/{server}/{lang}.json     → language assets

Usage:
  python scripts/release.py TQ           # create the release if missing
  python scripts/release.py TQ --check   # print "missing=true|false"

Requires environment variables:
  GITHUB_TOKEN  – Personal access token or Actions token
  GITHUB_REPO   – owner/repo

Only the newest build can be recovered, because latest/ holds only that one.
"""

import argparse
import os
import re
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LATEST_DIR = ROOT / "latest"

# | 2026-12-21 | [3871413](changelog/sisi/2026-Q4/3871413.md) | …
_INDEX_ROW = re.compile(r"^\| [\d-]+ \| \[(\d+)\]\(([^)]+)\)", re.MULTILINE)
# | zh | 20 | 991 | 0 |
_SUMMARY_ROW = re.compile(r"^\| ([a-z-]+) \| \d+ \|", re.MULTILINE)


def newest_build(server: str) -> tuple[int, str] | None:
    """Return (build, changelog path) from the top row of the index."""
    index = ROOT / f"CHANGELOG_{server}.md"
    if not index.exists():
        return None
    m = _INDEX_ROW.search(index.read_text(encoding="utf-8"))
    return (int(m[1]), m[2]) if m else None


class GitHub:

    def __init__(self) -> None:
        token = os.environ.get("GITHUB_TOKEN")
        repo = os.environ.get("GITHUB_REPO")
        if not token or not repo:
            raise RuntimeError("GITHUB_TOKEN and GITHUB_REPO must be set.")
        self.base = f"https://api.github.com/repos/{repo}"
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })

    def request(self,
                method: str,
                url: str,
                allow: tuple[int, ...] = (),
                **kwargs) -> requests.Response:
        """Call the API; raise on errors other than the *allow* statuses."""
        if not url.startswith("https://"):
            url = f"{self.base}/{url}"
        kwargs.setdefault("timeout", 30)
        r = self.session.request(method, url, **kwargs)
        if r.status_code not in allow:
            r.raise_for_status()
        return r

    def is_published(self, tag: str) -> bool:
        """Drafts are not returned by this endpoint."""
        r = self.request("GET", f"releases/tags/{tag}", allow=(404, ))
        return r.status_code == 200

    def clear_leftovers(self, tag: str) -> None:
        """Remove drafts and tags left behind by a failed attempt."""
        for release in self.request("GET", "releases?per_page=100").json():
            if release["draft"] and release["tag_name"] == tag:
                print(f"Deleting stale draft {release['id']}")
                self.request("DELETE", f"releases/{release['id']}")
        # 422: the ref does not exist
        self.request("DELETE", f"git/refs/tags/{tag}", allow=(422, ))

    def upload(self, release: dict, name: str, path: Path,
               content_type: str) -> None:
        data = path.read_bytes()
        self.request("POST",
                     release["upload_url"].split("{")[0],
                     params={"name": name},
                     headers={"Content-Type": content_type},
                     data=data,
                     timeout=120)
        print(f"  ✓ {name} ({len(data):,} bytes)")


def publish_release(github: GitHub, server: str, build: int,
                    changelog_path: str) -> str:
    """Create a draft, upload all assets, then publish.  Returns the URL."""
    server_lower = server.lower()
    tag = f"{server_lower}-{build}"
    md_path = ROOT / changelog_path
    summary = md_path.read_text(encoding="utf-8").split("\n## Details")[0]

    assets = [(f"{lang}_{build}.json",
               LATEST_DIR / server_lower / f"{lang}.json", "application/json")
              for lang in _SUMMARY_ROW.findall(summary)]
    assets.append((f"changes_{build}.md", md_path, "text/markdown"))
    # Fail before touching GitHub, e.g. if the sparse checkout is incomplete
    if missing := [str(path) for _, path, _ in assets if not path.exists()]:
        raise FileNotFoundError(f"Missing release assets: {missing}")

    github.clear_leftovers(tag)
    release = github.request(
        "POST",
        "releases",
        json={
            "tag_name": tag,
            "name": f"{server} Build {build}",
            "body": summary.replace(f"# Build {build}",
                                    f"# [Build {build}]({changelog_path})", 1),
            "draft": True,
            "prerelease": server == "SISI",
        }).json()

    for name, path, content_type in assets:
        github.upload(release, name, path, content_type)

    published = github.request("PATCH",
                               f"releases/{release['id']}",
                               json={
                                   "draft": False
                               }).json()
    return published["html_url"]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Publish the GitHub Release for the newest build.")
    parser.add_argument("server", choices=["TQ", "SISI", "tq", "sisi"])
    parser.add_argument("--check",
                        action="store_true",
                        help="Only report whether the release is missing")
    args = parser.parse_args()
    server = args.server.upper()

    newest = newest_build(server)
    github = GitHub() if newest else None
    missing = bool(newest) and not github.is_published(
        f"{server.lower()}-{newest[0]}")

    if args.check:
        print(f"missing={str(missing).lower()}")
    elif missing:
        print(f"Release published: {publish_release(github, server, *newest)}")
    else:
        print(f"[{server}] No release to create.")


if __name__ == "__main__":
    main()
