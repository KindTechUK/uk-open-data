# Fuel poverty

The `uk_open_data.fuel_poverty` module loads the Department for Energy Security
and Net Zero's
[sub-regional fuel poverty statistics](https://www.gov.uk/government/statistics/sub-regional-fuel-poverty-data-2026-2024-data)
for every council in England. It reads the 2026 edition, of figures for 2024.

## `load_fuel_poverty()`

```python
from uk_open_data.fuel_poverty import load_fuel_poverty

councils = load_fuel_poverty()
councils[["geography_name", "households_in_fuel_poverty"]]
```

It returns one row per council, 296 in all, as a pandas or polars table,
whichever you have:

| Column | What it holds |
|---|---|
| `geography_code` | The council's code, which joins to [boundaries](geo.md) and [statistics](ons.md) |
| `geography_name` | The council's name, as DESNZ gives it |
| `year` | The year the figures are for, such as 2024 |
| `households` | Households in the council's area |
| `households_in_fuel_poverty` | Households there in fuel poverty |
| `share_in_fuel_poverty` | The share of households in fuel poverty, as a percentage from 0 to 100 |

A household is in fuel poverty, by the **Low Income Low Energy Efficiency**
measure DESNZ uses, when its home has an energy efficiency rating of band D or
below, and paying to heat it would leave the household with an income below
the poverty line.

The figures count households, not people. They are **modelled estimates**, and
DESNZ publishes them as Official Statistics in Development. It says to use them
for general patterns, and to find places of particularly high or low fuel
poverty. A figure DESNZ does not give is missing (null), never zero. In 2024
every council has one.

The table covers England only. It also lists England, its regions and its
counties, which the loader leaves out, so adding up the councils gives
England's total and no household is counted twice. DESNZ also estimates fuel
poverty for each neighbourhood (LSOA), but says to treat those with caution, as
they rest on very small samples, so the loader does not read them.

Councils have the codes DESNZ gives them, which are today's, the same codes the
analyses compare in. To join them to figures in older codes, such as the 2021
Census tables, bring those forward with
[`uk_open_data.areas`](areas.md).

The figures are fetched once and held for the rest of the session.
`clear_cache()` forgets them.

## How the edition is found

DESNZ publishes a new edition each May, on a page of its own, and its
collection of fuel poverty statistics does not always list the latest. So the
loader reads one release page, `RELEASE_PAGE` in `fuel_poverty/api.py`. It asks
the [gov.uk content API](https://content-api.publishing.service.gov.uk/) for
that page's files, reads the first spreadsheet that holds `Table 2`, and reads
the year from the page's title. Moving to a new edition means changing
`RELEASE_PAGE`.

If the page names no year or lists no spreadsheet, or the table or a column it
reads has changed, or the table gives no figures, the loader fails with a
`ValueError` naming DESNZ's tables.
A weekly check fetches the edition to make sure it still reads.

## The source and how to credit it

| | |
|---|---|
| Publisher | Department for Energy Security and Net Zero |
| Coverage | England, yearly |
| Status | Official Statistics in Development, modelled estimates |
| Licence | [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| Credit | Source: Department for Energy Security and Net Zero, sub-regional fuel poverty statistics, 2026 (2024 data). Contains public sector information licensed under the Open Government Licence v3.0. |

`list_datasets()` lists it as `desnz-fuel-poverty`.
