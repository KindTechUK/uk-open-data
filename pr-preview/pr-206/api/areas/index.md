# Council codes

A council's code changes when councils merge or a boundary moves. On 1 April
2023, Allerdale, Carlisle and Copeland became Cumberland (`E06000063`). On 1
April 2025, Sheffield's code went from `E08000019` to `E08000039`, and
Barnsley's from `E08000016` to `E08000038`. Every source keeps the codes of
the year it was made: the 2021 Census figures use the councils of 2023, while
postcode lookups give today's. So figures from different sources line up only
once they use the same year's codes.

The `uk_open_data.areas` module brings any council code to today's. It reads
a small table that ships with the package, so it needs no network.

```python
from uk_open_data.areas import bring_forward, current_code

current_code("E08000019")   # 'E08000039', Sheffield
current_code("E07000190")   # 'E06000066': Taunton Deane, then Somerset West
                            # and Taunton, now Somerset
bring_forward({"E07000026": 10, "E07000028": 20, "E07000029": 5})
# {'E06000063': 35.0}: Allerdale, Carlisle and Copeland added up as Cumberland
```

## Functions

| Function | What it does |
|---|---|
| `current_code(code)` | Today's code for a council code from any year. Spaces around the code and its case do not count. Any other area code, such as a county's, comes back tidied, and anything else, such as a name, as given |
| `bring_forward(counts)` | Moves counts by council to today's codes, adding up councils that merged. For counts such as people or households, never for rates. A missing count raises an error, so a merged council is never part-counted |
| `todays_codes(codes)` | Today's code for each code given. An older code is left out when the council it became is also given by today's code, so figures listed under both are not counted twice |
| `retired(code)` | The change that retired a council code: its old name, the code that took its place and the day. None for a code in use today |
| `local_authorities()` | Today's councils across the UK: each code and its name |
| `code_changes()` | Every retired council code, with its name, the code that took its place and the day it did |
| `CODES_YEAR` | The year of ONS's council codes that today's codes are: 2025. The codes have not changed since |

A council whose boundary moved a little, rather than merging, counts whole
under its successor of the same name. Most of Barnsley stayed Barnsley in
2025, and a small part went to Sheffield, so figures for the old Barnsley
code count as Barnsley.

## Where the table comes from

The table is built from two ONS sources:

- the [Code History Database](https://geoportal.statistics.gov.uk/datasets/e0bc41722b1a4b76a6ecfff14f91cbb4), June 2026 edition, which records every change to a code;
- the list of local authority names and codes of April 2025, which gives today's councils.

It holds the 361 councils of the UK and 100 changes to their codes since 2009.
Every retired code leads to one of today's councils.

When ONS publishes new council codes, as it will when Surrey's councils are
reorganised in April 2027, the weekly check of the public sources fails and
says what to do. The steps are at the top of `areas/_ingestion.py`, the script
that rebuilds the table.

**Licensing:** Office for National Statistics, Open Government Licence v3.0.
`list_datasets()` lists it as `ons-code-history`.
