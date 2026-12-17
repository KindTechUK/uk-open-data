"""England's ceremonial counties, as the Lieutenancies Act 1997 sets them out.

They are the counties of the Lord-Lieutenants, which people still name a place
by, such as Berkshire, whose six councils ONS lists in no lookup. Schedule 1 to
the Act gives most of them as council areas, and the rest are the counties of
the Local Government Act 1972, such as Tyne and Wear.
"""

from __future__ import annotations

from functools import cache

from uk_open_data.areas import current_code, local_authorities, local_authority_lookup

# Each county's local authorities, by today's ONS codes, in the Act's words. A
# county's code, which starts E10, stands for its districts. First the counties
# of the Act's table, in its order, then the Local Government Act 1972's, then
# Greater London and the City of London. Stockton-on-Tees is in two, because the
# Act splits it at the River Tees. A county that shares a council's name, such as
# Dorset, is never named, because the council's name wins, and "Greater London"
# is London's 33 councils, the City's too. They are here so the table can be
# checked to hold every English council.
CEREMONIAL_COUNTIES: dict[str, tuple[str, ...]] = {
    # Bedford, Central Bedfordshire and Luton.
    "Bedfordshire": ("E06000055", "E06000056", "E06000032"),
    # Buckinghamshire and Milton Keynes.
    "Buckinghamshire": ("E06000060", "E06000042"),
    # Cambridgeshire (the county) and Peterborough.
    "Cambridgeshire": ("E10000003", "E06000031"),
    # Cheshire East, Cheshire West and Chester, Halton and Warrington.
    "Cheshire": ("E06000049", "E06000050", "E06000006", "E06000007"),
    # Cumberland and Westmorland and Furness.
    "Cumbria": ("E06000063", "E06000064"),
    # Derbyshire (the county) and Derby.
    "Derbyshire": ("E10000007", "E06000015"),
    # Devon (the county), Plymouth and Torbay.
    "Devon": ("E10000008", "E06000026", "E06000027"),
    # Bournemouth, Christchurch and Poole and Dorset.
    "Dorset": ("E06000058", "E06000059"),
    # County Durham, Darlington, Hartlepool and Stockton-on-Tees north of the Tees.
    "Durham": ("E06000047", "E06000005", "E06000001", "E06000004"),
    # East Riding of Yorkshire and Kingston upon Hull, City of.
    "The East Riding of Yorkshire": ("E06000011", "E06000010"),
    # East Sussex (the county) and Brighton and Hove.
    "East Sussex": ("E10000011", "E06000043"),
    # Essex (the county), Southend-on-Sea and Thurrock.
    "Essex": ("E10000012", "E06000033", "E06000034"),
    # Gloucestershire (the county) and South Gloucestershire.
    "Gloucestershire": ("E10000013", "E06000025"),
    # Hampshire (the county), Portsmouth and Southampton.
    "Hampshire": ("E10000014", "E06000044", "E06000045"),
    # Kent (the county) and Medway.
    "Kent": ("E10000016", "E06000035"),
    # Lancashire (the county), Blackburn with Darwen and Blackpool.
    "Lancashire": ("E10000017", "E06000008", "E06000009"),
    # Leicestershire (the county) and Leicester.
    "Leicestershire": ("E10000018", "E06000016"),
    # Lincolnshire (the county), North Lincolnshire and North East Lincolnshire.
    "Lincolnshire": ("E10000019", "E06000013", "E06000012"),
    # North Northamptonshire and West Northamptonshire.
    "Northamptonshire": ("E06000061", "E06000062"),
    # North Yorkshire, Middlesbrough, Redcar and Cleveland, York and Stockton-on-Tees
    # south of the Tees.
    "North Yorkshire": (
        "E06000065",
        "E06000002",
        "E06000003",
        "E06000014",
        "E06000004",
    ),
    # Nottinghamshire (the county) and Nottingham.
    "Nottinghamshire": ("E10000024", "E06000018"),
    # Shropshire and Telford and Wrekin.
    "Shropshire": ("E06000051", "E06000020"),
    # Somerset, Bath and North East Somerset and North Somerset.
    "Somerset": ("E06000066", "E06000022", "E06000024"),
    # Staffordshire (the county) and Stoke-on-Trent.
    "Staffordshire": ("E10000028", "E06000021"),
    # Wiltshire and Swindon.
    "Wiltshire": ("E06000054", "E06000030"),
    # Bracknell Forest, Reading, Slough, West Berkshire, Windsor and Maidenhead and
    # Wokingham.
    "Berkshire": (
        "E06000036",
        "E06000038",
        "E06000039",
        "E06000037",
        "E06000040",
        "E06000041",
    ),
    # Bristol, City of.
    "Bristol": ("E06000023",),
    # Cornwall and Isles of Scilly.
    "Cornwall": ("E06000052", "E06000053"),
    # Bolton, Bury, Manchester, Oldham, Rochdale, Salford, Stockport, Tameside, Trafford
    # and Wigan.
    "Greater Manchester": (
        "E08000001",
        "E08000002",
        "E08000003",
        "E08000004",
        "E08000005",
        "E08000006",
        "E08000007",
        "E08000008",
        "E08000009",
        "E08000010",
    ),
    # Herefordshire, County of.
    "Herefordshire": ("E06000019",),
    # Hertfordshire (the county).
    "Hertfordshire": ("E10000015",),
    # Isle of Wight.
    "Isle of Wight": ("E06000046",),
    # Knowsley, Liverpool, St. Helens, Sefton and Wirral.
    "Merseyside": ("E08000011", "E08000012", "E08000013", "E08000014", "E08000015"),
    # Norfolk (the county).
    "Norfolk": ("E10000020",),
    # Northumberland.
    "Northumberland": ("E06000057",),
    # Oxfordshire (the county).
    "Oxfordshire": ("E10000025",),
    # Rutland.
    "Rutland": ("E06000017",),
    # Barnsley, Doncaster, Rotherham and Sheffield.
    "South Yorkshire": ("E08000038", "E08000017", "E08000018", "E08000039"),
    # Suffolk (the county).
    "Suffolk": ("E10000029",),
    # Surrey (the county).
    "Surrey": ("E10000030",),
    # Gateshead, Newcastle upon Tyne, North Tyneside, South Tyneside and Sunderland.
    "Tyne and Wear": ("E08000037", "E08000021", "E08000022", "E08000023", "E08000024"),
    # Warwickshire (the county).
    "Warwickshire": ("E10000031",),
    # Birmingham, Coventry, Dudley, Sandwell, Solihull, Walsall and Wolverhampton.
    "West Midlands": (
        "E08000025",
        "E08000026",
        "E08000027",
        "E08000028",
        "E08000029",
        "E08000030",
        "E08000031",
    ),
    # West Sussex (the county).
    "West Sussex": ("E10000032",),
    # Bradford, Calderdale, Kirklees, Leeds and Wakefield.
    "West Yorkshire": ("E08000032", "E08000033", "E08000034", "E08000035", "E08000036"),
    # Worcestershire (the county).
    "Worcestershire": ("E10000034",),
    # The London boroughs, without the City of London.
    "Greater London": (
        "E09000002",
        "E09000003",
        "E09000004",
        "E09000005",
        "E09000006",
        "E09000007",
        "E09000008",
        "E09000009",
        "E09000010",
        "E09000011",
        "E09000012",
        "E09000013",
        "E09000014",
        "E09000015",
        "E09000016",
        "E09000017",
        "E09000018",
        "E09000019",
        "E09000020",
        "E09000021",
        "E09000022",
        "E09000023",
        "E09000024",
        "E09000025",
        "E09000026",
        "E09000027",
        "E09000028",
        "E09000029",
        "E09000030",
        "E09000031",
        "E09000032",
        "E09000033",
    ),
    # City of London.
    "City of London": ("E09000001",),
}


@cache
def ceremonial_councils() -> dict[str, dict[str, str]]:
    """Each ceremonial county's local authorities, code to name.

    An older code stands for today's council. One that ONS no longer lists is
    left out, so a change to councils fails the table's test, not every
    wider area.
    """
    names = local_authorities()
    districts: dict[str, list[str]] = {}
    for part in local_authority_lookup("county"):
        districts.setdefault(part.area_code, []).append(part.lad_code)
    return {
        county: {
            today: names[today]
            for area in areas
            for code in districts.get(area, [area])
            if (today := current_code(code)) in names
        }
        for county, areas in CEREMONIAL_COUNTIES.items()
    }
