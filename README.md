[![Archive Localisation Data](https://github.com/Kelly-Hsueh/EVE-localisation-json-archive/actions/workflows/localisation.yml/badge.svg)](https://github.com/Kelly-Hsueh/EVE-localisation-json-archive/actions/workflows/localisation.yml)

# EVE Localisation Archive

Automated daily archive of EVE Online localisation data for Tranquility (TQ) and Singularity (SISI), published as per-language JSON with per-build changelogs.

Languages: `de`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `ru`, `zh`.

## Getting the data

The current files are large (about 70 MB per language file on average), and the history is much larger. A full clone downloaded about 1.3 GiB as of December 2026, so pick the option that matches what you need.

| You need | Use |
|----------|-----|
| One or two language files | [Direct download](#direct-download) |
| The latest data, no history | [Shallow clone](#shallow-clone) |
| To change code or browse history | [Partial clone](#partial-clone) |

### Direct download

No Git required. Replace `tq` and `zh` with the server and language you want:

```bash
curl --compressed -fLO https://raw.githubusercontent.com/Kelly-Hsueh/EVE-localisation-json-archive/main/latest/tq/zh.json
```

Run the same command again to update.

### Shallow clone

```bash
git clone --depth=1 https://github.com/Kelly-Hsueh/EVE-localisation-json-archive.git
```

To update, fetch and reset instead of pulling:

```bash
git fetch --depth=1 origin main
git reset --hard origin/main
```

> [!WARNING]
> `git reset --hard` discards local commits and changes to tracked files. Use this only for a read-only copy.

Old objects are not removed immediately. To reclaim disk space:

```bash
git reflog expire --expire=now --all
git gc --prune=now
```

### Partial clone

Keeps the full commit history, but downloads old file contents only when needed:

```bash
git clone --filter=blob:none https://github.com/Kelly-Hsueh/EVE-localisation-json-archive.git
```

Update with `git pull` as usual. Commands that read old file contents, such as `git log -p` or `git blame`, need a network connection the first time.

### One server only

Add `--sparse` to either clone command, then choose the directories. Root files are always included.

```bash
git clone --depth=1 --filter=blob:none --sparse https://github.com/Kelly-Hsueh/EVE-localisation-json-archive.git
cd EVE-localisation-json-archive
git sparse-checkout set scripts latest/tq changelog/tq
```

## JSON format

Each `latest/{server}/{lang}.json` file is keyed by MessageID, with the English source next to the translation:

```json
{
    "123456": {
        "en": "Warp to selected location",
        "zh": "跃迁至所选位置"
    }
}
```

`en.json` has the `en` field only.

## Changelogs

- `CHANGELOG_TQ.md` and `CHANGELOG_SISI.md` are indexes with one row per build.
- Full details for each build are in `changelog/{server}/{year}-Q{quarter}/{build}.md`.

## Releases

GitHub Releases are tagged `tq-{build}` or `sisi-{build}` and contain:

- `{lang}_{build}.json`: one file for each language that changed in that build
- `changes_{build}.md`: the detailed diff

If publishing fails, the next workflow run retries it, as long as no newer build has replaced it.

A release does not necessarily include every language. For a complete current set, use `latest/`.

## Searching strings

`search_strings.py` searches the local JSON files and exports matches to TSV. It needs only the Python standard library.

```bash
# Case-insensitive substring match in all languages
python scripts/search_strings.py TQ "warp"

# Regex match in Chinese text only
python scripts/search_strings.py TQ "跃迁.*启动" --regex --lang zh

# Case-sensitive match with a custom output path
python scripts/search_strings.py SISI "Warp" --case-sensitive -o warp_strings.tsv
```

The output has a `messageID` column followed by one column per language. Tabs and line breaks inside game text are written as `\t`, `\n` and `\r`.

## Running the pipeline

Requires Python 3.11 or later.

```bash
pip install -r requirements.txt

python scripts/run.py TQ               # one server
python scripts/run.py TQ SISI          # both servers
python scripts/run.py TQ SISI --force  # re-download all languages
python scripts/release.py TQ           # publish the newest build if missing
```

The pipeline modifies `latest/`, `state/` and the changelogs in your working copy. `run.py` does not publish anything. `release.py` needs `GITHUB_TOKEN` and `GITHUB_REPO`; run it only after the changes are pushed.

`state/` is updated only after a server is processed successfully. If a run fails, `latest/` and the changelog index are restored, so you can simply run it again.

## Repository layout

```
latest/{tq,sisi}/     current JSON files
changelog/{tq,sisi}/  per-build changelogs, grouped by quarter
state/                last processed build numbers and file hashes
scripts/
├── run.py              orchestrates fetch → merge → changelog
├── fetch.py            downloads changed pickles from the EVE CDN
├── merge.py            exports merged language JSON
├── changelog.py        generates Markdown changelogs
├── release.py          publishes the GitHub Release after push
└── search_strings.py   searches strings and exports TSV
.github/workflows/localisation.yml   daily GitHub Actions workflow
```

## Acknowledgements

Thanks to [EstamelGG](https://github.com/EstamelGG) for his help during the design phase.

## Legal

Scripts in this repository are released under the MIT License.  
EVE Online localisation content is © Fenris Creations ehf. All rights reserved.  
This project is not affiliated with or endorsed by Fenris Creations.
