# Datasets

Every published dataset the analyses and the fixed loaders rest on. A result
cites a dataset by its id. Beyond these, [`load_ons`](ons.md) can fetch any
table Nomis publishes, and [`load_geodata`](geo.md) any boundary set on the ONS
Open Geography Portal.

<!-- datasets:start -->
| Dataset | Id | Publisher | Topic | Areas | Nations | Licence | Used by | Can be kept |
|---|---|---|---|---|---|---|---|---|
| [English Indices of Deprivation 2025 (File 7)](https://assets.publishing.service.gov.uk/media/691ded56d140bbbaa59a2a7d/File_7_IoD2025_All_Ranks_Scores_Deciles_Population_Denominators.csv) | `iod-2025` | Ministry of Housing, Communities and Local Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | England | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban` | Yes |
| [Welsh Index of Multiple Deprivation (WIMD) 2025: index and domain ranks and groups, for Lower layer Super Output Areas](https://stats.gov.wales/en-GB/9706edd9-73ad-4902-bb12-7ccd7038626e) | `wimd-2025` | Welsh Government, through StatsWales | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | Wales | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban` | Yes |
| [Population estimates - small area (2021 based) by single year of age - England and Wales (NM_2014_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2014_1.def.sdmx.json) | `nomis-nm_2014_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | Wales | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban` | Yes |
| [Transport connectivity metric](https://www.gov.uk/government/publications/transport-connectivity-metric) | `dft-connectivity-2025` | Department for Transport | [transport](https://www.data.gov.uk/collections/transport) | Lower layer Super Output Areas (2021) | England and Wales | Open Government Licence v3.0 | `reach-connectivity` | Yes |
| [Rural Urban Classification (2021) of Lower layer Super Output Areas](https://geoportal.statistics.gov.uk/datasets/9dbf7613cbb147b8bb8627ddb3568cff) | `ons-rural-urban-2021` | Office for National Statistics, Open Geography Portal | [land-and-property](https://www.data.gov.uk/collections/land-and-property) | Lower layer Super Output Areas (2021) | England and Wales | Open Government Licence v3.0 | `reach-rural-urban` | Yes |
| [RM024 - Economic activity status by sex by age (NM_2124_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2124_1.def.sdmx.json) | `nomis-nm_2124_1` | Office for National Statistics, through Nomis | [business-and-economy](https://www.data.gov.uk/collections/business-and-economy) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [TS008 - Sex (NM_2028_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2028_1.def.sdmx.json) | `nomis-nm_2028_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance`, `who-we-miss` | Yes |
| [TS011 - Households by deprivation dimensions (NM_2031_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2031_1.def.sdmx.json) | `nomis-nm_2031_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [RM028 - Ethnic group by occupancy rating (bedrooms) (NM_2128_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2128_1.def.sdmx.json) | `nomis-nm_2128_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Statutory homelessness: detailed local authority-level tables](https://www.gov.uk/government/statistical-data-sets/live-tables-on-homelessness) | `mhclg-homelessness` | Ministry of Housing, Communities and Local Government | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2025) | England | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Households for which assistance has been provided by outcome (Housing (Wales) Act 2014)](https://stats.gov.wales/en-GB/e856209f-09d4-4e98-824c-19c101813f67) | `welsh-government-homelessness` | Welsh Government, through StatsWales | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2025) | Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Sub-regional fuel poverty statistics](https://www.gov.uk/government/statistics/sub-regional-fuel-poverty-data-2026-2024-data) | `desnz-fuel-poverty` | Department for Energy Security and Net Zero | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2025) | England | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Children in low income families: local area statistics](https://www.gov.uk/government/collections/children-in-low-income-families-local-area-statistics) | `dwp-children-low-income` | Department for Work and Pensions | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England, Wales, Scotland and Northern Ireland | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Immigration system statistics: asylum seekers in receipt of support by local authority (table Asy_D11)](https://www.gov.uk/government/statistical-data-sets/immigration-system-statistics-data-tables) | `home-office-asylum-support` | Home Office | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2025) | England, Wales, Scotland and Northern Ireland | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Childhood vaccination coverage statistics (COVER programme)](https://www.gov.uk/government/collections/cover-of-vaccination-evaluated-rapidly-cover-programme-statistics) | `ukhsa-childhood-vaccinations` | UK Health Security Agency | [people](https://www.data.gov.uk/collections/people) | Counties and unitary authorities (2023) | England | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Crime in England and Wales: Police Force Area data tables](https://www.ons.gov.uk/peoplepopulationandcommunity/crimeandjustice/datasets/policeforceareadatatables) | `ons-police-recorded-crime` | Office for National Statistics, from Home Office police recorded crime | [people](https://www.data.gov.uk/collections/people) | Community safety partnerships (2025) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` | Yes |
| [TS021 - Ethnic group (NM_2041_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2041_1.def.sdmx.json) | `nomis-nm_2041_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `who-we-miss` | Yes |
| [TS038 - Disability (NM_2056_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2056_1.def.sdmx.json) | `nomis-nm_2056_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `who-we-miss` | Yes |
| [postcodes.io](https://postcodes.io) | `postcodes-io` | postcodes.io, built on the ONS Postcode Directory | [land-and-property](https://www.data.gov.uk/collections/land-and-property) | Postcodes | England, Wales, Scotland and Northern Ireland | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` | No |
| [Postcode to 2021 Census Output Area to Lower Layer Super Output Area to Middle Layer Super Output Area to Local Authority District Lookup in the UK](https://geoportal.statistics.gov.uk) | `ons-postcode-lookup` | Office for National Statistics | [land-and-property](https://www.data.gov.uk/collections/land-and-property) | Postcodes | England and Wales | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` | Yes |
| [Local Authority Districts (December 2025) Boundaries UK](https://geoportal.statistics.gov.uk/) | `ons-local-authority-centres` | Office for National Statistics, Open Geography Portal | [environment](https://www.data.gov.uk/collections/environment) | Local authority districts (2025) | England and Wales | Open Government Licence v3.0 | `access-distance` | Yes |
| [Lower layer Super Output Areas (December 2021) Boundaries EW](https://geoportal.statistics.gov.uk/) | `ons-neighbourhood-centres-2021` | Office for National Statistics, Open Geography Portal | [environment](https://www.data.gov.uk/collections/environment) | Lower layer Super Output Areas (2021) | England and Wales | Open Government Licence v3.0 | `access-distance` | Yes |
| [Composite UK Index of Multiple Deprivation](https://raw.githubusercontent.com/mysociety/composite_uk_imd/main/data/uk_index/UK_IMD_E.csv) | `mysociety-composite-uk-imd` | mySociety | [people](https://www.data.gov.uk/collections/people) | Neighbourhoods, data zones and super output areas | England, Wales, Scotland and Northern Ireland | Creative Commons Attribution 4.0 | Loader only | No |
| [English Indices of Deprivation 2019 (File 7)](https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/845345/File_7_-_All_IoD2019_Scores__Ranks__Deciles_and_Population_Denominators_3.csv) | `iod-2019` | Ministry of Housing, Communities and Local Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2011) | England | Open Government Licence v3.0 | Loader only | Yes |
| [Welsh Index of Multiple Deprivation 2019](https://www.gov.wales/sites/default/files/statistics-and-research/2022-02/welsh-index-multiple-deprivation-2019-index-and-domain-ranks-by-small-area.ods) | `wimd-2019` | Welsh Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2011) | Wales | Open Government Licence v3.0 | Loader only | No |
| [Scottish Index of Multiple Deprivation 2020](https://www.gov.scot/binaries/content/documents/govscot/publications/statistics/2020/01/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/documents/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/govscot%3Adocument/SIMD%2B2020v2%2B-%2Branks.xlsx) | `simd-2020` | Scottish Government | [people](https://www.data.gov.uk/collections/people) | Data zones (2011) | Scotland | Open Government Licence v3.0 | Loader only | No |
| [Northern Ireland Multiple Deprivation Measure 2017](https://admin.opendatani.gov.uk/dataset/e202fde9-7f0b-4d88-8711-e18a8817cff8/resource/60f31f62-53e7-424c-8fb5-d3b1c66ea277/download/nimdm2017-soa.csv) | `nimdm-2017` | Northern Ireland Statistics and Research Agency | [people](https://www.data.gov.uk/collections/people) | Super output areas (2001) | Northern Ireland | Open Government Licence v3.0 | Loader only | No |
| [Code History Database, with local authority names and codes](https://geoportal.statistics.gov.uk/datasets/e0bc41722b1a4b76a6ecfff14f91cbb4) | `ons-code-history` | Office for National Statistics, Open Geography Portal | [government-and-parliament](https://www.data.gov.uk/collections/government-and-parliament) | Local authorities, by every year's codes | England, Wales, Scotland and Northern Ireland | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance`, `who-we-miss` | No |
| [Local authority to county, community safety partnership, police force area, combined authority and region lookups, with 2021 Census residents](https://geoportal.statistics.gov.uk/) | `ons-local-authority-lookups` | Office for National Statistics, Open Geography Portal and Nomis | [government-and-parliament](https://www.data.gov.uk/collections/government-and-parliament) | Local authority districts (2025), with their counties, community safety partnerships, police force areas, combined authorities and regions | England and Wales | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` | No |
| [Lieutenancies Act 1997, Schedule 1: the counties of England](https://www.legislation.gov.uk/ukpga/1997/23/schedule/1) | `lieutenancies-act-1997` | The National Archives, legislation.gov.uk | [government-and-parliament](https://www.data.gov.uk/collections/government-and-parliament) | Local authority districts (2025), by ceremonial county | England | Open Government Licence v3.0 | `reach-deprivation`, `reach-connectivity`, `reach-rural-urban`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` | No |
| [Explore education statistics API](https://api.education.gov.uk/statistics/docs/) | `dfe-education-statistics` | Department for Education | [people](https://www.data.gov.uk/collections/people) | Local authorities (upper tier), and others | England | Open Government Licence v3.0 | Loader only | No |
<!-- datasets:end -->

"Nations" are the nations the package reads a dataset for. "Loader only" means a
loader offers it, but no analysis uses it yet. "Can be kept" means a copy can be
kept on your machine, so it is read from there instead of the network.

## Keeping the datasets on this machine

To run the analyses without the network, as a server does, keep the datasets
they use. Do it once while online, and again when new figures are published:

```python
from uk_open_data.analyses import download_datasets

download_datasets()                           # every dataset an analysis uses
download_datasets(["dft-connectivity-2025"])  # or the ones you name, by id
```

Or on the [command line](cli.md#datasets-download-id):

```bash
uk-open-data datasets download
```

Only public figures are fetched. The copies go in the same data folder as the
[postcode table](postcodes.md#looking-up-postcodes-on-this-machine), and a
result that used one says so in its sources. A dataset's own page shows how to
keep it with other choices, such as another year.

Figures that are fetched are held in memory for as long as the program runs,
so a second run does not ask again. `clear_caches()` forgets them all, and the
next run fetches them afresh:

```python
from uk_open_data.analyses import clear_caches

clear_caches()
```

In code, `list_datasets()` returns this list:
[Data sources](data-sources.md#datasets-the-package-uses) explains each field
and what the list leaves out. To add a dataset, see
[Add a data source](../contribute/add-a-data-source.md).
