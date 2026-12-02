from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    # Vår egen användarmodell. Tom nu, men ALLT (filer, logg, remisser)
    # pekar hit via settings.AUTH_USER_MODEL. Auth-personen fyller på senare med
    # t.ex. personnummer och yrkesroll (läkare / sjuksköterska / distriktsläkare).
    pass
