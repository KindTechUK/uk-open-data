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

## Noticing newer editions

Most loaders find the newest edition themselves. Some read one edition the
package pins, because a publisher's next edition can change its layout. For
each of these, a watch in `WATCHES` in `src/uk_open_data/_editions.py` asks the
publisher's own list which edition is the newest:

```bash
uv run python -m uk_open_data._editions
```

It prints nothing when every pin is the newest. Otherwise it writes a table of
the newer editions, with what to change for each, and the datasets it could not
check, such as a page that has moved. For the postcode lookup it also reads the
newer edition's council codes, and names any the package does not know: new
council codes mean councils were reorganised, which is a release of its own.

`.github/workflows/editions.yml` runs it every Monday and keeps one issue,
"Newer editions of pinned datasets", up to date: opened when something is newer
or could not be checked, updated when that changes, and closed when every pin
is the newest again. A newer edition is not a fault, so it never fails a run.
Moving to it is a person's job, because layouts change. For the postcode
lookup, follow [How is the postcode table refreshed?](#how-is-the-postcode-table-refreshed)
before a release. The weekly job has already done its council-code check.

A loader that pins an edition needs a watch in `WATCHES` in `_editions.py`.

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
`PUBLISHED_TABLE` in `src/uk_open_data/postcodes/offline.py` names. Refresh it
at least every six months: a table that old misses about 0.4% of the postcodes
in use, mostly on new housing estates.

1. Download the newest edition of the lookup from the Open Geography Portal.
   `SOURCE_NAME` in the same file is its title, and ONS puts the edition in
   brackets before "Lookup". If that title has no edition for the latest of
   those months, check whether ONS has renamed it.
2. Check that its council codes are ones the package knows:

   ```bash
   uv run python - PCD_OA21_LSOA21_MSOA21_LAD_NOV26_UK_LU.zip <<'PY'
   import sys
   from pathlib import Path
   from uk_open_data.areas import local_authorities
   from uk_open_data.postcodes.offline import _source_rows

   councils = {row["ladcd"].strip() for row in _source_rows(Path(sys.argv[1]))}
   codes = {code for code in councils if code.startswith(("E", "W"))}
   print(len(codes), "council codes, new:", sorted(codes - local_authorities().keys()))
   PY
   ```

   If any code is new, councils were reorganised: stop. Moving to new council
   codes starts with rebuilding the council tables, which sets `CODES_YEAR`; the
   steps are at the top of `src/uk_open_data/areas/_ingestion.py`. It also moves
   the maps' outlines and the workspace, so it is a release of its own, planned
   with them.
3. If ONS has renamed the lookup, change `SOURCE_NAME` now, and have
   `_source_name()` give earlier editions the title they were published under.
   The build writes the title into the table, and a published table can't be
   changed once its SHA-256 is pinned. Then run
   `uv run --group dev pytest tests/test_docs.py`, and paste the table it prints
   into the [Datasets](docs/api/datasets.md) page.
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
   the edition, count and size on the [Postcodes](docs/api/postcodes.md) page.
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
