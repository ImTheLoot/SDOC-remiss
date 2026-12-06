from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = 'audit'
    
    def ready(self):
        # Kopplar in signalmottagarna när Django startar
        from . import signals  # noqa: F401