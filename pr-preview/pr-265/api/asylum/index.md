# Asylum support

The `uk_open_data.asylum` module loads table Asy_D11 of the Home Office's
[immigration system statistics](https://www.gov.uk/government/statistical-data-sets/immigration-system-statistics-data-tables):
the people seeking asylum who were in receipt of Home Office support on the
last day of a quarter, in each council in the United Kingdom.

## `load_asylum_support(quarter)`

```python
from uk_open_data.asylum import load_asylum_support

people = load_asylum_support("latest")
people.groupby("geography_name")["people"].sum()
```

`quarter` has no default, so your code says which figures it reads. The latest
changes every quarter:

| `quarter` | What it reads |
|---|---|
| `"latest"` | The latest quarter in the latest workbook |
| A date, such as `"30 Jun 2026"` | The quarter ending that day, written as the Home Office writes it. Quarters end on 31 Mar, 30 Jun, 30 Sep and 31 Dec |
| `"all"` | Every quarter since 2014 |

A date the tables don't hold raises a `ValueError` that says which dates they
run from and to.

It returns a row for each council, type of support and type of accommodation
on each date, as a pandas or polars table, whichever you have:

| Column | What it holds |
|---|---|
| `geography_code` | The council's code, as the Home Office gives it: the codes of April 2025 in recent quarters. They join to [boundaries](geo.md) and [statistics](ons.md) |
| `geography_name` | The council's name |
| `date` | The last day of the quarter, such as "30 Sep 2026" |
| `support_type` | "Section 95", "Section 98" or "Section 4", the part of the Immigration and Asylum Act 1999 the support is given under |
| `accommodation_type` | Such as "Dispersal Accommodation", "Contingency Accommodation - Hotel", "Initial Accommodation" or "Subsistence Only", for people who live with friends or family and get money to live on |
| `people` | Main applicants and their dependants |

Councils in all four nations are listed: 347 on 30 September 2026, with 93,453
people. A council with no one on support that day is not listed. Section 4
support before 2018 has no council, so its code and name are missing (null).
Children seeking asylum on their own are not counted: councils support them,
not the Home Office.

The [analyses](analyses.md#need-against-reach) take these figures as the need
`people_seeking_asylum_supported`. It counts everyone on support in each
council in England and Wales on the latest date. A council the Home Office
doesn't list counts as none.

The workbook is fetched once and held for the rest of the session.
`clear_cache()` forgets it, to fetch a new quarter.

## Where the figures come from

The Home Office publishes a new workbook every quarter, at a new address, on
the immigration system statistics data tables page. The loader asks the
[gov.uk content API](https://content-api.publishing.service.gov.uk/) for that
page and reads the file whose title starts "Asylum seekers in receipt of Home
Office support by local authority detailed datasets". It reads the sheet
`Data_Asy_D11`, not the pivot table beside it.

If the page lists no such file, or the sheet or a column the loader reads has
changed, it fails with a `ValueError` naming the Home Office's tables. A
weekly check fetches the latest workbook to make sure it still reads.

Published by the Home Office under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
Credit it as: "Source: Home Office, Immigration system statistics, licensed
under the Open Government Licence v3.0."
