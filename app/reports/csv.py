import csv
from io import StringIO

from fastapi import Response


def download(filename: str, headers: list[str], rows) -> Response:
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def decimal_text(value, precision: int) -> str:
    return format(value, f".{precision}f").replace(".", ",")
