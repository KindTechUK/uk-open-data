# Package FAQ

## Is this `uk_open_data.geo`, and can we keep developing more subpackages?

**Short answer:** `uk-open-data` is the package installed from PyPI, and
`uk_open_data` is the name it is imported by. It includes `uk_open_data.geo`,
`uk_open_data.ons`, `uk_open_data.postcodes`, and `uk_open_data.imd`. Each
subpackage has its own Python import path, but all share one package version
and release.

```bash
uv init                       # if you are not in a uv project yet
uv add uk-open-data pandas    # or polars
```

```python
from uk_open_data.geo import load_geodata
from uk_open_data.ons import load_ons
```

The package was called `kindtech` up to version 0.1. The `kindtech` project on
PyPI stays at 0.1.0 and gets no new releases. To move to the new name, run
`uv remove kindtech`, then `uv add uk-open-data`, and change imports from
`kindtech` to `uk_open_data`.

New modules can be added under `src/uk_open_data/<name>/` and included in future
`uk-open-data` releases. Because they remain inside the same distribution, they do
not need separate PyPI registrations. Add tests and API documentation alongside
each new module, and include any bundled data in the package configuration.

### Sources

- [API reference](../api/index.md): available modules and their imports.
- [Package configuration](https://github.com/KindTechUK/uk-open-data/blob/v0.1.0/pyproject.toml): one distribution name and version.
- [Released package tree](https://github.com/KindTechUK/uk-open-data/tree/v0.1.0/src/kindtech): subpackages included in 0.1.0.

Check the package configuration and tagged source tree when the package layout
changes or a new release adds modules.

_Created: 2026-09-20 · Updated: 2026-11-29 · Verified: 2026-11-29 · Scope/version: 0.2_

## Which projects on PyPI does a release publish?

**Short answer:** One. A version tag publishes
[`uk-open-data`](https://pypi.org/project/uk-open-data/).
[`kindtech`](https://pypi.org/project/kindtech/), the old name, stays at 0.1.0
and gets no new releases.

The release uses Trusted Publishing: the `uk-open-data` project on PyPI has a
trusted publisher that names this repository, the workflow file `release.yml`
and the environment `pypi`.

To release, set the version in `pyproject.toml`, complete the release checks,
and push the matching `v*` tag when the release is approved. The workflow
checks that the tag matches the version, then publishes `uk-open-data`.

### Sources

- [Release workflow](https://github.com/KindTechUK/uk-open-data/blob/main/.github/workflows/release.yml): the checks and the publishing job.
- [uk-open-data on PyPI](https://pypi.org/project/uk-open-data/): released versions.
- [First release, 0.1.0](https://pypi.org/project/kindtech/0.1.0/): published as `kindtech`.

Recheck the PyPI project and its trusted publisher before a release.

_Created: 2026-09-20 · Updated: 2026-11-29 · Verified: 2026-11-29 (0.2.0a1 published) · Scope/version: 0.2_
