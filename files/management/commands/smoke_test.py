from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from files import services as files
from files.models import StoredFile, Attachment
from activitylog import services as log
from activitylog.models import Event, ReadReceipt


class Command(BaseCommand):
    help = "Bevisar hela pipelinen: spara fil -> koppla -> logga -> läsekvitto."

    def handle(self, *args, **options):
        User = get_user_model()
        user, _ = User.objects.get_or_create(username="smoke", defaults={"is_staff": True})

        # 1. Spara en fil och koppla den till användaren.
        #    (target kan vara VILKET objekt som helst - remiss, journal, ...)
        attachment = files.attach(
            ContentFile(b"test: det har ar en liten testjournal", name="testjournal.txt"),
            to=user,
            attached_by=user,
            kind="journal",
        )

        # 2. Logga händelser och skapa läsekvitto.
        log.log(user, "file.uploaded", target=user, filename="testjournal.txt")
        log.mark_delivered(user, user)
        log.mark_opened(user, user)

        # 3. Visa vad som hamnade i databasen.
        self.stdout.write(self.style.SUCCESS("\nOK - pipelinen funkar:\n"))
        self.stdout.write(f"  StoredFile : {StoredFile.objects.count()} rad(er)")
        self.stdout.write(f"  Attachment : {Attachment.objects.count()} rad(er)  ({attachment})")
        self.stdout.write(f"  Event      : {Event.objects.count()} rad(er)")
        for e in Event.objects.all()[:10]:
            self.stdout.write(f"      - {e.created_at:%H:%M:%S}  {e.verb}  (actor={e.actor})")
        self.stdout.write(f"  ReadReceipt: {ReadReceipt.objects.count()} rad(er)")
        for r in ReadReceipt.objects.all():
            self.stdout.write(
                f"      - {r.user}: levererad={r.delivered_at} "
                f"oppnad={r.first_opened_at} antal={r.open_count}"
            )
