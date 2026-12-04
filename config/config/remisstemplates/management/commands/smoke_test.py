from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from activitylog import services as log
from activitylog.models import Event, ReadReceipt
from files import services as files
from files.models import Attachment, StoredFile
from remisstemplates.models import Field, Section, Template
from remisstemplates.pdf import export_pdf
from remisstemplates.services import snapshot


class Command(BaseCommand):
    help = "Bevisar hela pipelinen: spara fil -> koppla -> logga -> läsekvitto -> PDF."

    def handle(self, *args, **options):
        User = get_user_model()
        user, _ = User.objects.get_or_create(username="smoke", defaults={"is_staff": True})

        # 1. Spara en fil och koppla den (target kan vara VILKET objekt som helst).
        attachment = files.attach(
            ContentFile(b"test: det har ar en liten testjournal", name="testjournal.txt"),
            to=user, attached_by=user, kind="journal",
        )

        # 2. Läsekvitto.
        log.mark_delivered(user, user)
        log.mark_opened(user, user)

        # 3. Mall -> snapshot -> PDF (användaren står in för en remiss).
        t, _ = Template.objects.get_or_create(name="Smoke-mall")
        s, _ = Section.objects.get_or_create(template=t, order=1, heading="Orsak")
        Field.objects.get_or_create(section=s, order=1, kind="text", label="Frågeställning")
        user.template_snapshot = snapshot(t)
        user.answers = {str(s.fields.first().pk): "Synnedsättning höger öga"}
        pdf = export_pdf(user, user=user)

        # 4. Visa vad som hamnade i databasen.
        self.stdout.write(self.style.SUCCESS("\nOK - pipelinen funkar:\n"))
        self.stdout.write(f"  StoredFile : {StoredFile.objects.count()} rad(er)")
        self.stdout.write(f"  Attachment : {Attachment.objects.count()} rad(er)  ({attachment}, {pdf})")
        self.stdout.write(f"  Event      : {Event.objects.count()} rad(er)")
        for e in Event.objects.all()[:10]:
            self.stdout.write(f"      - {e.created_at:%H:%M:%S}  {e.verb}  (actor={e.actor})")
        self.stdout.write(f"  ReadReceipt: {ReadReceipt.objects.count()} rad(er)")
        for r in ReadReceipt.objects.all():
            self.stdout.write(
                f"      - {r.user}: levererad={r.delivered_at} "
                f"oppnad={r.first_opened_at} antal={r.open_count}"
            )
