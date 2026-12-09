from django.db import models


class Template(models.Model):
    """En remissmall för en verksamhet (t.ex. optikerremiss)."""
    verksamhet = models.ForeignKey(
        "accounts.Verksamhet", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mallar",
    )
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Section(models.Model):
    template = models.ForeignKey(Template, on_delete=models.CASCADE, related_name="sections")
    order = models.PositiveIntegerField(default=0)
    heading = models.CharField(max_length=200)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.heading


class Field(models.Model):
    class Kind(models.TextChoices):
        TEXT = "text", "Kort text"
        TEXTAREA = "textarea", "Lång text"
        CHOICE = "choice", "Val"
        CHECKBOX = "checkbox", "Kryssruta"
        DATE = "date", "Datum"
        IMAGE = "image", "Bild"

    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="fields")
    order = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.TEXT)
    label = models.CharField(max_length=200)
    help_text = models.CharField(max_length=500, blank=True)
    required = models.BooleanField(default=False)
    choices = models.JSONField(default=list, blank=True)  # används bara när kind == "choice"

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.label
