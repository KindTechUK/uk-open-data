"""Small OpenDocument spreadsheets built from rows, to stand in for a download."""

from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MIMETYPE = "application/vnd.oasis.opendocument.spreadsheet"
MANIFEST = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
 manifest:version="1.2">
 <manifest:file-entry manifest:full-path="/" manifest:media-type="{MIMETYPE}"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>
"""
CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
 xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 office:version="1.2">
<office:body><office:spreadsheet>{tables}</office:spreadsheet></office:body>
</office:document-content>
"""


def ods(sheets: dict[str, list[list[object]]]) -> bytes:
    """Write sheets of rows as the bytes of an .ods file.

    Numbers become number cells, dates date cells, ``None`` an empty cell and
    anything else text.
    """
    tables = "".join(
        f"<table:table table:name={quoteattr(name)}>"
        + "".join(_row(row) for row in rows)
        + "</table:table>"
        for name, rows in sheets.items()
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", MIMETYPE, compress_type=ZIP_STORED)
        archive.writestr("META-INF/manifest.xml", MANIFEST, ZIP_DEFLATED)
        archive.writestr("content.xml", CONTENT.format(tables=tables), ZIP_DEFLATED)
    return buffer.getvalue()


def _row(cells: list[object]) -> str:
    """One row of cells."""
    cells_xml = "".join(_cell(cell) for cell in cells)
    return f"<table:table-row>{cells_xml}</table:table-row>"


def _cell(value: object) -> str:
    """One cell, typed as a number, a date, text or nothing."""
    if value is None:
        return "<table:table-cell/>"
    if isinstance(value, date):
        return (
            f'<table:table-cell office:value-type="date" '
            f'office:date-value="{value.isoformat()}">'
            f"<text:p>{value.isoformat()}</text:p></table:table-cell>"
        )
    if isinstance(value, int | float) and not isinstance(value, bool):
        return (
            f'<table:table-cell office:value-type="float" office:value="{value}">'
            f"<text:p>{value}</text:p></table:table-cell>"
        )
    return (
        '<table:table-cell office:value-type="string">'
        f"<text:p>{escape(str(value))}</text:p></table:table-cell>"
    )
