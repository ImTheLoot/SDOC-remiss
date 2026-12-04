from django.contrib.auth import get_user_model
from django.test import TestCase

from .services import history, log, mark_delivered, mark_opened
from .models import Event
from .verbs import DELIVERED, OPENED

User = get_user_model()


class EventAppendOnlyTests(TestCase):
    def test_update_raises(self):
        e = log(None, DELIVERED)
        e.verb = "x"
        with self.assertRaises(RuntimeError):
            e.save()

    def test_delete_raises(self):
        with self.assertRaises(RuntimeError):
            log(None, DELIVERED).delete()


class ReceiptTests(TestCase):
    def setUp(self):
        self.target = User.objects.create(username="target")
        self.user = User.objects.create(username="reader")

    def test_mark_delivered_twice_logs_once(self):
        mark_delivered(self.target, self.user)
        mark_delivered(self.target, self.user)
        self.assertEqual(history(self.target).filter(verb=DELIVERED).count(), 1)

    def test_mark_opened_twice(self):
        first = mark_opened(self.target, self.user).first_opened_at
        r2 = mark_opened(self.target, self.user)
        self.assertEqual(r2.open_count, 2)
        self.assertEqual(r2.first_opened_at, first)
        self.assertEqual(history(self.target).filter(verb=OPENED).count(), 2)


class LogViewTests(TestCase):
    def setUp(self):
        self.target = User.objects.create(username="target")
        self.staff = User.objects.create(username="staffperson", is_staff=True)
        self.non_staff = User.objects.create(username="patient")

    def test_list_requires_staff(self):
        from django.urls import reverse

        self.client.force_login(self.non_staff)
        self.assertEqual(self.client.get(reverse("activitylog:list")).status_code, 403)

    def test_list_filters_by_verb(self):
        from django.urls import reverse

        log(self.staff, OPENED)
        log(self.staff, DELIVERED)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("activitylog:list"), {"verb": OPENED})
        self.assertEqual([e.verb for e in r.context["events"]], [OPENED])

    def test_list_filters_by_actor_and_date(self):
        from django.urls import reverse
        from django.utils import timezone

        log(self.staff, OPENED)
        log(self.non_staff, OPENED)
        self.client.force_login(self.staff)
        r = self.client.get(reverse("activitylog:list"),
                            {"actor": self.non_staff.pk, "date": timezone.now().date().isoformat()})
        self.assertEqual([e.actor for e in r.context["events"]], [self.non_staff])

    def test_list_ignores_non_ascii_digit_actor(self):  # deferred minor
        from django.urls import reverse

        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("activitylog:list"), {"actor": "²"}).status_code, 200)

    def test_history_tag_renders_receipts(self):
        from django.template import Context, Template

        mark_opened(self.target, self.staff)
        html = Template("{% load activitylog_tags %}{% history_for obj %}").render(Context({"obj": self.target}))
        self.assertIn("staffperson", html)
        self.assertIn(OPENED, html)


class AuditTrailIntegrityTests(TestCase):  # final review I-1
    def test_queryset_update_raises(self):
        log(None, DELIVERED)
        with self.assertRaises(RuntimeError):
            Event.objects.update(verb="x")

    def test_queryset_delete_raises(self):
        log(None, DELIVERED)
        with self.assertRaises(RuntimeError):
            Event.objects.all().delete()

    def test_deleting_user_with_events_is_blocked(self):
        from django.db.models import ProtectedError

        u = User.objects.create(username="actor")
        log(u, OPENED)
        with self.assertRaises(ProtectedError):
            u.delete()

    def test_base_manager_update_raises(self):  # review 2, minor 4
        log(None, DELIVERED)
        with self.assertRaises(RuntimeError):
            Event._base_manager.all().update(verb="tampered")
