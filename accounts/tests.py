from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import User
from .personnummer import fodelsedatum, normalisera


class PersonnummerTest(TestCase):
    def test_normalisera(self):
        for varde in ["200207151234", "20020715-1234", "20020715 1234"]:
            with self.subTest(varde=varde):
                self.assertEqual(normalisera(varde), "20020715-1234")

    def test_fel_antal_siffror(self):
        for varde in ["", "0207151234", "2002071512345", "2002071a1234", None]:
            with self.subTest(varde=varde):
                with self.assertRaises(ValidationError):
                    normalisera(varde)

    def test_fodelsedatum(self):
        self.assertEqual(str(fodelsedatum("20020715-1234")), "2002-07-15")

    def test_skapa_anvandare_sparar_med_bindestreck(self):
        user = User.objects.create_user("200207151234", "x")
        self.assertEqual(user.personnummer, "20020715-1234")

    def test_skapa_anvandare_med_fel_format_ger_fel(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user("0207151234", "x")
        self.assertEqual(User.objects.count(), 0)

    def test_ej_angiven_yrkesroll_ar_personal(self):
        user = User.objects.create_user("200207151234", "x", yrkesroll="ej_angiven")
        self.assertTrue(user.ar_personal)
        self.assertEqual(user.get_yrkesroll_display(), "Ej angiven")
