# Homelessness

The `uk_open_data.homelessness` module loads the Ministry of Housing,
Communities and Local Government's
[statutory homelessness tables](https://www.gov.uk/government/statistical-data-sets/live-tables-on-homelessness)
for every council in England. It reads the latest quarter.

It also loads the Welsh Government's figures for every council in Wales, from
StatsWales: see [Wales](#wales-load_homelessness_walesyear).

## `load_homelessness()`

```python
from uk_open_data.homelessness import load_homelessness

councils = load_homelessness()
councils[["geography_name", "households_owed_a_duty"]]
```

It returns one row per council (local housing authority), 296 in all, as a
pandas or polars table, whichever you have:

| Column | What it holds |
|---|---|
| `geography_code` | The council's code, which joins to [boundaries](geo.md) and [statistics](ons.md) |
| `geography_name` | The council's name, as MHCLG gives it |
| `quarter` | The quarter the figures are for, such as "April to June 2026" |
| `households_owed_a_duty` | Households the council assessed as owed a prevention or relief duty in the quarter (table A1) |
| `households_in_temporary_accommodation` | Households in temporary accommodation the council arranged, on the last day of the quarter (table TA1) |

A council owes a **prevention duty** to a household threatened with
homelessness within 56 days, and a **relief duty** to one that is already
homeless. A household is counted once, when it is first assessed. Temporary
accommodation is counted by the council that placed the household, even when
the home is in another council's area.

The figures count households, not people.

Councils have the codes MHCLG gives them, which are today's, the same codes the
analyses compare in. To join them to figures in older codes, such as the 2021
Census tables, bring those forward with
[`uk_open_data.areas`](areas.md).

### Councils with no figures

Some councils send MHCLG no figures for a quarter, and MHCLG holds a few
figures back. Their counts are missing (null), never zero. In April to June
2026, 6 councils had no figures for duties owed and 11 had none for temporary
accommodation. MHCLG's own totals for England estimate these councils, so
adding up the councils gives less than the national total.

The figures are fetched once and held for the rest of the session.
`clear_cache()` forgets them, with Wales's, to fetch a new quarter.

## How the latest quarter is found

MHCLG publishes a new spreadsheet every quarter, at a new address, and revises
earlier quarters later. The loader asks the
[gov.uk content API](https://content-api.publishing.service.gov.uk/) for the
page's files and takes the latest quarter's "Detailed local authority level
tables". Each table's title runs to a few lines, so the loader finds its header
by its first cell, "Organisation Identification Code".

If the page lists no quarter's tables, or a table or column it reads has
changed, the loader fails with a `ValueError` naming MHCLG's tables. A weekly
check fetches the latest quarter to make sure it still reads.

## The source and how to credit it

| | |
|---|---|
| Publisher | Ministry of Housing, Communities and Local Government |
| Coverage | England, quarterly |
| Licence | [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| Credit | Source: Ministry of Housing, Communities and Local Government, statutory homelessness detailed local authority-level tables, April to June 2026. Contains public sector information licensed under the Open Government Licence v3.0. |

`list_datasets()` lists it as `mhclg-homelessness`.

## Wales: `load_homelessness_wales(year)`

Wales has its own homelessness law, the Housing (Wales) Act 2014, and the
Welsh Government publishes its own figures on
[StatsWales](https://stats.gov.wales/en-GB/e856209f-09d4-4e98-824c-19c101813f67):
the households that councils in Wales helped under each duty, by financial
year.

```python
from uk_open_data.homelessness import load_homelessness_wales

councils = load_homelessness_wales("latest")
councils[["geography_name", "relief_households"]]
```

`year` has no default, so your code says which figures it reads:

| `year` | What it reads |
|---|---|
| `"latest"` | The latest financial year, such as 2025-26 |
| A year, such as `"2024-25"` | That financial year, written as StatsWales writes it |
| `"all"` | Every year since 2015-16 |

A year the table doesn't hold raises a `ValueError` that names the years it
runs from and to.

It returns one row per council in Wales and year, 22 councils a year:

| Column | What it holds |
|---|---|
| `geography_code` | The council's code, matched by ONS from the name StatsWales gives, as StatsWales gives no code |
| `geography_name` | The council's name |
| `year` | The financial year, such as "2025-26" |
| `prevention_households` | Households threatened with homelessness whose prevention duty (section 66) ended in the year |
| `prevention_successful` | Those whose homelessness was prevented |
| `relief_households` | Homeless households whose relief duty (section 73) ended in the year |
| `relief_successful` | Those whose homelessness was relieved |
| `main_duty_households` | Households unintentionally homeless and in priority need whose main housing duty (section 75) ended in the year |
| `main_duty_discharged` | Those for whom the duty was positively discharged |

Each count is of households whose duty **ended** in the year, whatever the
outcome. A household whose homelessness could not be prevented goes on to the
relief duty, so it can be counted under both. StatsWales rounds each count to
the nearest 3 and holds back any below 3, so such a count is missing (null),
never zero.

Wales's duties are not England's, which come from the Homelessness Reduction
Act 2017, so these figures are not set beside MHCLG's. The
[analyses](analyses.md#need-against-reach) take two needs for Wales alone:
`helped_under_prevention_duty_wales` and `helped_under_relief_duty_wales`.

The loader reads the whole table, every year at once, from the StatsWales API
as CSV, and keeps the rows of each council's number of households. Rows for
Wales and its regions, rates per 10,000 households and percentages are left
out. A place that is neither Wales, one of its regions nor a council, a count
that is not a number, or a council's count given twice raises a `ValueError`
saying StatsWales's table has changed. The figures are fetched once and held
for the rest of the session. `clear_cache()` forgets them, with England's.

| | |
|---|---|
| Publisher | Welsh Government, through StatsWales |
| Coverage | Wales, yearly from 2015-16 |
| Licence | [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) |
| Credit | Source: Welsh Government, households for which assistance has been provided by outcome, StatsWales. Contains public sector information licensed under the Open Government Licence v3.0. |

`list_datasets()` lists it as `welsh-government-homelessness`.
