# Datasets

Every published dataset the package loads, in one list. Each row says who
publishes it, which [data.gov.uk](https://www.data.gov.uk/) topic it belongs
under, the areas its figures are for, the nations it covers, its licence, and
the analyses that use it. An analysis result cites a dataset by its id.

<!-- datasets:start -->
| Dataset | Id | Publisher | Topic | Areas | Nations | Licence | Used by |
|---|---|---|---|---|---|---|---|
| [English Indices of Deprivation 2025 (File 7)](https://assets.publishing.service.gov.uk/media/691ded56d140bbbaa59a2a7d/File_7_IoD2025_All_Ranks_Scores_Deciles_Population_Denominators.csv) | `iod-2025` | Ministry of Housing, Communities and Local Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | England | Open Government Licence v3.0 | `reach-deprivation` |
| [Welsh Index of Multiple Deprivation (WIMD) 2025: index and domain ranks and groups, for Lower layer Super Output Areas](https://stats.gov.wales/en-GB/9706edd9-73ad-4902-bb12-7ccd7038626e) | `wimd-2025` | Welsh Government, through StatsWales | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | Wales | Open Government Licence v3.0 | `reach-deprivation` |
| [Population estimates - small area (2021 based) by single year of age - England and Wales (NM_2014_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2014_1.def.sdmx.json) | `nomis-nm_2014_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2021) | England and Wales | Open Government Licence v3.0 | `reach-deprivation` |
| [RM024 - Economic activity status by sex by age (NM_2124_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2124_1.def.sdmx.json) | `nomis-nm_2124_1` | Office for National Statistics, through Nomis | [business-and-economy](https://www.data.gov.uk/collections/business-and-economy) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance` |
| [TS008 - Sex (NM_2028_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2028_1.def.sdmx.json) | `nomis-nm_2028_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `need-reach`, `provision-gap`, `access-distance`, `who-we-miss` |
| [TS021 - Ethnic group (NM_2041_1)](https://www.nomisweb.co.uk/api/v01/dataset/NM_2041_1.def.sdmx.json) | `nomis-nm_2041_1` | Office for National Statistics, through Nomis | [people](https://www.data.gov.uk/collections/people) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `who-we-miss` |
| [postcodes.io](https://postcodes.io) | `postcodes-io` | postcodes.io, built on the ONS Postcode Directory | [land-and-property](https://www.data.gov.uk/collections/land-and-property) | Postcodes | England, Wales, Scotland and Northern Ireland | Open Government Licence v3.0 | `reach-deprivation`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` |
| [Postcode to OA (2021) to LSOA to MSOA to LAD Best Fit Lookup in the UK](https://geoportal.statistics.gov.uk) | `ons-postcode-lookup` | Office for National Statistics | [land-and-property](https://www.data.gov.uk/collections/land-and-property) | Postcodes | England and Wales | Open Government Licence v3.0 | `reach-deprivation`, `who-we-miss`, `need-reach`, `provision-gap`, `access-distance` |
| [Local Authority Districts (December 2023) Boundaries UK](https://geoportal.statistics.gov.uk/) | `ons-local-authority-centres-2023` | Office for National Statistics, Open Geography Portal | [environment](https://www.data.gov.uk/collections/environment) | Local authority districts (2023) | England and Wales | Open Government Licence v3.0 | `access-distance` |
| [Lower layer Super Output Areas (December 2021) Boundaries EW](https://geoportal.statistics.gov.uk/) | `ons-neighbourhood-centres-2021` | Office for National Statistics, Open Geography Portal | [environment](https://www.data.gov.uk/collections/environment) | Lower layer Super Output Areas (2021) | England and Wales | Open Government Licence v3.0 | `access-distance` |
| [Composite UK Index of Multiple Deprivation](https://raw.githubusercontent.com/mysociety/composite_uk_imd/main/data/uk_index/UK_IMD_E.csv) | `mysociety-composite-uk-imd` | mySociety | [people](https://www.data.gov.uk/collections/people) | Neighbourhoods, data zones and super output areas | England, Wales, Scotland and Northern Ireland | Creative Commons Attribution 4.0 | Loader only |
| [English Indices of Deprivation 2019 (File 7)](https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/845345/File_7_-_All_IoD2019_Scores__Ranks__Deciles_and_Population_Denominators_3.csv) | `iod-2019` | Ministry of Housing, Communities and Local Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2011) | England | Open Government Licence v3.0 | Loader only |
| [Welsh Index of Multiple Deprivation 2019](https://www.gov.wales/sites/default/files/statistics-and-research/2022-02/welsh-index-multiple-deprivation-2019-index-and-domain-ranks-by-small-area.ods) | `wimd-2019` | Welsh Government | [people](https://www.data.gov.uk/collections/people) | Lower layer Super Output Areas (2011) | Wales | Open Government Licence v3.0 | Loader only |
| [Scottish Index of Multiple Deprivation 2020](https://www.gov.scot/binaries/content/documents/govscot/publications/statistics/2020/01/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/documents/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/scottish-index-of-multiple-deprivation-2020-ranks-and-domain-ranks/govscot%3Adocument/SIMD%2B2020v2%2B-%2Branks.xlsx) | `simd-2020` | Scottish Government | [people](https://www.data.gov.uk/collections/people) | Data zones (2011) | Scotland | Open Government Licence v3.0 | Loader only |
| [Northern Ireland Multiple Deprivation Measure 2017](https://admin.opendatani.gov.uk/dataset/e202fde9-7f0b-4d88-8711-e18a8817cff8/resource/60f31f62-53e7-424c-8fb5-d3b1c66ea277/download/nimdm2017-soa.csv) | `nimdm-2017` | Northern Ireland Statistics and Research Agency | [people](https://www.data.gov.uk/collections/people) | Super output areas (2001) | Northern Ireland | Open Government Licence v3.0 | Loader only |
<!-- datasets:end -->

"Loader only" means a loader offers the dataset, but no analysis uses it yet.
The list leaves out a Nomis table you choose yourself as a need, and the
boundary outlines a map draws: maps credit those in their footnote.

## The same list in code

```python
from uk_open_data.analyses import list_datasets

for dataset in list_datasets():
    print(dataset.source.id, dataset.source.publisher, dataset.used_by)
```

[Data sources](data-sources.md#datasets-the-package-uses) explains each field.
To load the data itself, see [Deprivation](imd.md), [ONS statistics](ons.md),
[Postcodes](postcodes.md) and [Geographic data](geo.md). To use it with your own
data, see [Analyses](analyses.md).

## Adding a dataset

A dataset joins this list when it is added to `list_datasets()`. A test fails
until its row is on this page too, and prints the row to add. See
[Add a data source](../contribute/add-a-data-source.md).
