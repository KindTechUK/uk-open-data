# Rural and urban neighbourhoods

The `uk_open_data.rural_urban` module loads the Office for National Statistics'
[Rural Urban Classification (2021)](https://geoportal.statistics.gov.uk/datasets/9dbf7613cbb147b8bb8627ddb3568cff)
of every neighbourhood in England and Wales.

ONS puts each neighbourhood in one of six classes. It looks at the settlement
most of its residents live in: urban, a larger rural one or a smaller rural
one. Then it looks at whether they can reach a major town or city, of more
than 75,000 people, easily or not: "nearer to" or "further from" one. The
classification follows the 2021 Census, and changes only with the next one.

## `load_rural_urban()`

```python
from uk_open_data.rural_urban import load_rural_urban

classes = load_rural_urban()
classes[["geography_code", "ruc_code", "urban_rural"]]
```

It returns one row per 2021 neighbourhood (Lower layer Super Output Area):
35,672 rows. `geography_code` joins to [boundaries](geo.md),
[statistics](ons.md) and the [deprivation index](imd.md). The table is pandas or
polars, whichever you have.

| Column | What it holds |
|---|---|
| `geography_code` | The neighbourhood's 2021 code, such as `E01000001` |
| `geography_name` | Its name, such as "City of London 001A" |
| `ruc_code` | Its class, by ONS's code |
| `ruc_name` | Its class, as ONS names it |
| `urban_rural` | "Urban" or "Rural" |

The six classes, in ONS's order: urban, larger rural, then smaller rural, each
nearer to a major town or city before further from one. The order is not a
scale: a larger rural place further from a city is not less rural than a
smaller one nearer.

| `ruc_code` | `ruc_name` | `urban_rural` | Neighbourhoods |
|---|---|---|---|
| `UN1` | Urban: Nearer to a major town or city | Urban | 27,106 |
| `UF1` | Urban: Further from a major town or city | Urban | 2,451 |
| `RLN1` | Larger rural: Nearer to a major town or city | Rural | 2,127 |
| `RLF1` | Larger rural: Further from a major town or city | Rural | 1,021 |
| `RSN1` | Smaller rural: Nearer to a major town or city | Rural | 1,735 |
| `RSF1` | Smaller rural: Further from a major town or city | Rural | 1,232 |

"Further from a major town or city" is about the size of places and the
distance between them. It says nothing about buses or services: for that, see
[transport connectivity](connectivity.md).

## In the analyses

[Reach against rural and urban neighbourhoods](analyses.md#reach-against-rural-and-urban-neighbourhoods)
sets the people a charity reaches in rural neighbourhoods, and in each of the
six classes, against the residents there.

## Keeping the classes on this machine

ONS gives the table a thousand rows at a time, so fetching it takes 36
pages. Keep the classes once, when a server is built:

```python
from uk_open_data.rural_urban import download_rural_urban

download_rural_urban()
```

From then on `load_rural_urban()` reads the copy, from the data folder beside
the postcode table (see [Postcodes](postcodes.md)), and uses no network.
`rural_urban_path()` says where the copy is, or `None` when there is none, and
`kept_rural_urban_note()` gives the note it was kept with, such as when it was
fetched, so a result can cite it.

## What is left out

ONS also classifies output areas, and local authorities by their 2024 codes.
The loader reads only the neighbourhoods. The table also gives each
neighbourhood's Welsh name, which the loader leaves out.

## The source and how to credit it

| | |
|---|---|
| Publisher | Office for National Statistics, Open Geography Portal |
| Edition | 2021, on 2021 neighbourhoods |
| Licence | [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/), under the [ONS geography licence](https://www.ons.gov.uk/methodology/geography/licences) |
| Credit | Source: Office for National Statistics licensed under the Open Government Licence v.3.0 |
