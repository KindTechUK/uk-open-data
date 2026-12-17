# Developer Guide

This guide provides instructions for developers working on the Kindtech project.

## Setup

Kindtech uses `uv` for dependency management instead of traditional pip. Make sure you have `uv` installed before proceeding and that you become familiar
with `uv`'s syntax.

### Initial Setup

Instead of the traditional `pip install -e .`, use:

```bash
# Clone the repository
git clone https://github.com/KindTechUK/uk-open-data
cd uk-open-data

# Install the package in development mode with all dev dependencies
uv sync --group dev
```

## Tests

Run the tests with pytest:

```bash
uv run pytest
```

## Code Quality Tools

### Ruff

We use Ruff for linting and formatting. Run:

```bash
# Lint the code
uv run --group dev ruff check .

# Format the code
uv run --group dev ruff format .
```

### Pre-commit

We use prek to ensure code quality before committing:

```bash
# Install pre-commit hooks
uv run --group dev prek install

# Run pre-commit on all files
uv run --group dev prek run --all-files
```

## Checking the public sources

The tests never reach the network: every public source is faked. A separate
set of checks, marked `live`, asks the real source of each dataset in
`list_datasets()` whether it still answers as the package expects. A normal
`pytest` run leaves them out. Run them with:

```bash
uv run --group dev pytest -m live
```

Each check fetches through the package's own download or load call, into a
temporary data folder, and reads back what it kept, so a source that answers
with nothing fails too. `.github/workflows/sources.yml` runs them every Monday
and opens an issue, or adds to the open one, when a source fails.

The checks cover the datasets in the list only. The boundary outlines the maps
draw are not in the list, so they are not checked. The ONS postcode lookup is
checked through the table this package publishes from it, not the ONS file
itself.

Every dataset in `list_datasets()` needs a check in `PROBES` in
`tests/test_live_sources.py`. A test in the normal run fails until it has one.

## Documentation

Documentation is built using MkDocs:

```bash
# Serve documentation locally
uv run --group dev mkdocs serve

# Build documentation
uv run --group dev mkdocs build --strict
```

## Releases

PyPI releases are published by `.github/workflows/release.yml` when a version tag
such as `v0.2.0` is pushed. A tag publishes one project, `uk-open-data`.

Before tagging, refresh the postcode table if ONS has published a newer edition
(see below). Then set the version in `pyproject.toml`, run `uv lock`, merge the
change to `main`, and confirm CI passes. The workflow verifies that the tag
matches the version, builds and smoke-tests the wheel and source distribution,
generates attestations, and publishes through the `pypi` environment using
Trusted Publishing. Do not upload distributions manually.

### How is the postcode table refreshed?

ONS publishes its postcode lookup four times a year, in February, May, August
and November. Each version of the package fetches the one edition that
`PUBLISHED_TABLE` in `src/uk_open_data/postcodes/offline.py` names, so refresh
it before a release when a newer edition is out, and at least every six months.
A table six months old misses about 0.4% of the postcodes in use, mostly on new
housing estates.

1. Download the newest "Postcode to 2021 Census Output Area to Lower Layer
   Super Output Area to Middle Layer Super Output Area to Local Authority
   District (*Month Year*) Lookup in the UK" from the Open Geography Portal.
   Editions before November 2026 were called "Postcode to OA (2021) to LSOA to
   MSOA to LAD Best Fit Lookup".
2. Check that its council codes are ones the package knows:

   ```bash
   uv run python - PCD_OA21_LSOA21_MSOA21_LAD_NOV26_UK_LU.zip <<'PY'
   import csv, io, sys, zipfile
   from uk_open_data.areas import local_authorities

   with zipfile.ZipFile(sys.argv[1]) as archive:
       name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
       rows = csv.reader(io.TextIOWrapper(archive.open(name), encoding="utf-8-sig"))
       column = [heading.strip().lower() for heading in next(rows)].index("ladcd")
       councils = {row[column].strip() for row in rows}
   codes = {code for code in councils if code.startswith(("E", "W"))}
   print(len(codes), "council codes, new:", sorted(codes - local_authorities().keys()))
   PY
   ```

   If any code is new, councils were reorganised: stop. Moving to new council
   codes also moves `CODES_YEAR` in `uk_open_data.areas`, the maps' outlines
   and the workspace, so it is a release of its own, planned with them.
3. If ONS has renamed the lookup, change `SOURCE_NAME` now, and have
   `_source_name()` give earlier editions the title they were published under.
   The build writes the title into the table, and a published table can't be
   changed once its SHA-256 is pinned.
4. Build the table, which prints its size and SHA-256:

   ```bash
   uv run uk-open-data postcodes build PCD_OA21_LSOA21_MSOA21_LAD_NOV26_UK_LU.zip \
     postcodes-november-2026.gz --edition "November 2026"
   ```

5. Publish the file as a GitHub release named after it, not marked as latest:

   ```bash
   gh release create postcodes-november-2026 postcodes-november-2026.gz \
     --title "Postcode table, November 2026" --latest=false
   ```

6. Point `PUBLISHED_TABLE` at the file, with its SHA-256 and edition. Change
   the edition, count and size on the [Postcodes](docs/api/postcodes.md) page,
   and paste the table the Datasets page's test prints if it fails.
7. Run `uv run --group dev pytest -m live -k ons-postcode-lookup`. It fetches
   the published file and checks its SHA-256.

Never delete an old `postcodes-*` release: earlier versions of the package
still fetch it.

### What happened to `kindtech`, the old name?

Version 0.1.0 was published as `kindtech`. That project stays on PyPI at 0.1.0
and gets no new releases. `uk-open-data` holds only `uk_open_data`, so it never
overwrites the `kindtech` folder an old install left behind.

### What does PyPI need to accept a release?

The `uk-open-data` project has a trusted publisher that names this repository,
the workflow `release.yml` and the environment `pypi`. A release from any other
repository, workflow or environment is refused.

### Why test installed wheel and source distributions?

A successful build proves only that archives were created. CI installs the wheel
and source distribution in isolation to verify their bundled data, then exercises
the pandas and Polars backends separately.

### What must the first release verify?

Before pushing `v0.1.0`, confirm the tag matches the merged package version and
that CI passes on the exact `main` commit. After the tag triggers the workflow,
verify the published filenames and hashes on PyPI and clean-install the released
artifacts before closing the release issue.
