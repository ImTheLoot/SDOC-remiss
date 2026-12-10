from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from accounts.models import Grupp, Organisation, User
from audit.models import Aktivitet
from files import services as files
from referrals.models import Patient, Remissmall
from referrals.services import oppna, skicka_remiss
from remisstemplates.pdf import export_pdf


class Command(BaseCommand):
    help = "Bevisar hela kedjan: mall -> remiss -> fil -> öppning -> PDF -> aktivitetslogg."

    def handle(self, *args, **options):
        org, _ = Organisation.objects.get_or_create(namn="Smoke-kliniken")
        avs, _ = User.objects.get_or_create(
            personnummer="19000101-0001", defaults={"yrkesroll": "lakare", "organisation": org})
        mott, _ = User.objects.get_or_create(
            personnummer="19000101-0002", defaults={"yrkesroll": "lakare", "organisation": org})
        grupp, _ = Grupp.objects.get_or_create(namn="Smoke-grupp", organisation=org)
        grupp.medlemmar.add(mott)
        patient, _ = Patient.objects.get_or_create(
            personnummer="19000101-0003", defaults={"fornamn": "Smoke", "efternamn": "Patient"})
        mall, _ = Remissmall.objects.get_or_create(
            organisation=org, namn="Smoke-mall",
            defaults={"falt": [{"namn": "fraga", "etikett": "Frågeställning", "typ": "text"}]})

        remiss = skicka_remiss(avs, patient, grupp, mall=mall,
                               mall_data={"fraga": "Synnedsättning höger öga"})
        files.attach(ContentFile(b"en liten testjournal", name="testjournal.txt"),
                     remiss=remiss, attached_by=avs, kind="journal")
        oppna(remiss, mott)
        pdf = export_pdf(remiss, user=mott)

        self.stdout.write(self.style.SUCCESS(f"\nOK - remiss #{remiss.pk}, PDF: {pdf.filename}\n"))
        for a in Aktivitet.objects.filter(remiss=remiss).order_by("tidpunkt"):
            self.stdout.write(f"  {a}")
