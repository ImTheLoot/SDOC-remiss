import datetime

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from accounts.models import User, Verksamhet
from audit.models import Aktivitet
from files import services as files
from referrals.models import Patient
from referrals.services import oppna, skicka_remiss
from remisstemplates.models import Field, Section, Template
from remisstemplates.pdf import export_pdf
from remisstemplates.services import snapshot


class Command(BaseCommand):
    help = "Bevisar hela kedjan: mall -> remiss -> fil -> öppning -> PDF -> aktivitetslogg."

    def handle(self, *args, **options):
        ogon, _ = Verksamhet.objects.get_or_create(namn="Smoke-kliniken")
        avs, _ = User.objects.get_or_create(
            personnummer="190001010001", defaults={"yrkesroll": "lakare", "verksamhet": ogon})
        mott, _ = User.objects.get_or_create(
            personnummer="190001010002", defaults={"yrkesroll": "lakare", "verksamhet": ogon})
        patient, _ = Patient.objects.get_or_create(
            personnummer="190001010003",
            defaults={"fornamn": "Smoke", "efternamn": "Patient", "fodelsedatum": datetime.date(1900, 1, 1)})

        t, _ = Template.objects.get_or_create(name="Smoke-mall", verksamhet=ogon)
        s, _ = Section.objects.get_or_create(template=t, order=1, heading="Orsak")
        f, _ = Field.objects.get_or_create(section=s, order=1, kind="text", label="Frågeställning")

        remiss = skicka_remiss(avs, patient, mott, text="Smoke")
        remiss.mall_data = {"mall": snapshot(t), "svar": {str(f.pk): "Synnedsättning höger öga"}}
        remiss.save(update_fields=["mall_data"])

        files.attach(ContentFile(b"en liten testjournal", name="testjournal.txt"),
                     remiss=remiss, attached_by=avs, kind="journal")
        oppna(remiss, mott)
        pdf = export_pdf(remiss, user=mott)

        self.stdout.write(self.style.SUCCESS(f"\nOK - remiss #{remiss.pk}, PDF: {pdf.filename}\n"))
        for a in Aktivitet.objects.filter(remiss=remiss).order_by("tidpunkt"):
            self.stdout.write(f"  {a}")
