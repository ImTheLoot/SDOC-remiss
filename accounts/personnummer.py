"""Personnummer: ett format i hela systemet, ÅÅÅÅMMDD-XXXX.

Man får skriva med eller utan bindestreck (och med mellanslag).
Allt sparas med bindestreck, så att samma person aldrig finns i två format.
"""

import re
from datetime import date

from django.core.exceptions import ValidationError


def normalisera(varde):
    """'200207151234', '20020715-1234' och '20020715 1234' blir '20020715-1234'.

    Kastar ValidationError om det inte blir exakt 12 siffror.
    """
    siffror = re.sub(r"[\s-]", "", str(varde or ""))
    if len(siffror) != 12 or not siffror.isdigit():
        raise ValidationError(
            "Personnumret måste vara 12 siffror (ÅÅÅÅMMDD-XXXX).",
            code="ogiltigt_format",
        )
    return f"{siffror[:8]}-{siffror[8:]}"


def fodelsedatum(personnummer):
    """Födelsedatumet i personnumret, som ett date.

    Samordningsnummer (dag + 60) räknas om till rätt dag.
    Kastar ValidationError om datumet inte finns, t.ex. månad 13.
    """
    siffror = normalisera(personnummer).replace("-", "")
    ar, manad, dag = int(siffror[0:4]), int(siffror[4:6]), int(siffror[6:8])
    if dag > 60:  # samordningsnummer
        dag -= 60
    try:
        return date(ar, manad, dag)
    except ValueError:
        raise ValidationError(
            "Personnumret innehåller inget giltigt datum.",
            code="ogiltigt_datum",
        )
