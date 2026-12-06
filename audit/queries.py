"""Vem får se vilka delar av aktivitetsloggen.

- Superuser (IT/systemadmin) ser allt.
- Verksamhetsadmin ser sin egen verksamhets logg, plus allt som gäller
  remisser som personal i verksamheten har skickat ("har den kommit fram?").
- Alla andra ser ingenting.
"""

from django.db.models import Q

from .models import Aktivitet


def far_se_logg(anvandare):
    """True om användaren får öppna aktivitetsloggen över huvud taget."""
    if not anvandare.is_authenticated or not anvandare.is_active:
        return False
    return anvandare.is_superuser or anvandare.ar_verksamhetsadmin


def synlig_logg(anvandare):
    """De loggrader användaren får se, nyast först."""
    qs = Aktivitet.objects.select_related("anvandare", "remiss", "verksamhet")
    if not far_se_logg(anvandare):
        return qs.none()
    if anvandare.is_superuser:
        return qs
    if anvandare.verksamhet_id:
        egen = anvandare.verksamhet_id
        return qs.filter(
            Q(verksamhet_id=egen) | Q(remiss__avsandare__verksamhet_id=egen)
        )
    return qs.none()