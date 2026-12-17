# Children in low income families

The `uk_open_data.low_income` module loads the Department for Work and
Pensions'
[children in low income families: local area statistics](https://www.gov.uk/government/collections/children-in-low-income-families-local-area-statistics)
for every council in the United Kingdom. It reads the latest financial year.

## `load_low_income()`

```python
from uk_open_data.low_income import load_low_income

councils = load_low_income()
councils[["geography_name", "children_before_housing_costs"]]
```

It returns one row per council, 361 in all, as a pandas or polars table,
whichever you have:

| Column | What it holds |
|---|---|
| `geography_code` | The council's code in April 2023, which joins to [boundaries](geo.md) and [statistics](ons.md) |
| `geography_name` | The council's name, as DWP gives it. For a Welsh council DWP gives the English and Welsh names, such as "Cardiff / Caerdydd", and only the English one is kept |
| `year` | The financial year the figures are for, such as "FYE 2025", the year ending in March 2025 |
| `children_before_housing_costs` | Children under 16 in relative low income families, before housing costs |
| `share_before_housing_costs` | The same children as a percentage of all the council's children under 16, from 0 to 100, such as 27.2 |
| `children_after_housing_costs` | Children under 16 in relative low income families, after housing costs |
| `share_after_housing_costs` | The same children as a percentage of all the council's children under 16, from 0 to 100 |

A family is on **relative low income** when its income, adjusted for the size
of the family, is below 60% of the UK's median income that year. **Before
housing costs** is DWP's headline measure, with the longer series. **After
housing costs** takes rent or mortgage out of income first, so more children
count where housing costs more. DWP gives after housing costs figures from the
financial year ending 2024.

The figures count children under 16, not people of every age. A family is
counted only if it claimed Child Benefit and Universal Credit, tax credits or
Housing Benefit at some point in the year, so a family on low income that
claimed none of these is missed. DWP calibrates the counts to its national
survey, Households Below Average Income, and works out the shares from ONS's
mid-year population estimates. Both are provisional, and DWP may revise them in
the next release.

Councils have the codes of April 2023, as DWP gives them. Since then, Barnsley
and Sheffield have new codes. To join the figures to today's councils, bring
them forward with [`uk_open_data.areas`](areas.md). The
[analyses](analyses.md#need-against-reach) take these counts as the needs
`children_in_low_income_families` and
`children_in_low_income_families_after_housing_costs`, for England and Wales,
and bring the codes forward for you.

A figure DWP marks as not available is missing (null), never zero. In the
release for 2022 to 2025, every council had every figure.

The figures are fetched once and held for the rest of the session.
`clear_cache()` forgets them, to fetch a new release.

## How the latest release is found

DWP publishes a new release every March, at a new address. The loader asks the
[gov.uk content API](https://content-api.publishing.service.gov.uk/) for the
collection, takes the first page of statistics in its "Latest release" group,
and reads that release's spreadsheet. Each table's title runs to a few lines,
so the loader finds its header by its first cell, "Local Authority", whatever
note mark it has. It reads the latest year that both tables have.

If the collection lists no latest release, or a table or column the loader
reads has changed, it fails with a `ValueError` naming DWP's statistics. A
weekly check fetches the latest release to make sure it still reads.

## The source and how to credit it

| | |
|---|---|
| Publisher | Department for Work and Pensions |
| Coverage | United Kingdom, yearly |
| Licence | [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| Credit | Source: Department for Work and Pensions, children in low income families: local area statistics, financial year ending 2025. Contains public sector information licensed under the Open Government Licence v3.0. |

`list_datasets()` lists it as `dwp-children-low-income`.
