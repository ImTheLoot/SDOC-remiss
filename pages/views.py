from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required, user_passes_test

from django.contrib.auth import get_user_model
from django.db.models import Q

User = get_user_model()

from referrals.queries import patientens_remisser
from referrals.models import Remiss
from referrals.services import oppna, skicka_patientremiss

from datetime import date, timedelta
from django.core.exceptions import ValidationError
from referrals.models import Patient, Remiss
from referrals.services import EjBehorig, OgiltigStatus, skicka_remiss, spara_utkast
from accounts.personnummer import normalisera

from datetime import timedelta
from django.utils import timezone

from .forms import PatientremissForm, SkapaAnvandareForm, RedigeraAnvandareForm, GruppForm
from accounts.models import Grupp
from audit.logg import logga
from audit.models import Aktivitet

#kontrollera roll, utifrån fälten på vår User i databasen (accounts.User)
def is_admin(user):
    # organisationsadmin (t.ex. överläkare) eller IT-superuser
    return user.is_superuser or user.ar_organisationsadmin

def is_patient(user):
    # konton som är kopplade till en patientrad (Patient.konto)
    return user.ar_patient

def is_personal(user):
    # alla som jobbar i vården (har en yrkesroll), samt admins
    return user.ar_personal or is_admin(user)

#skicka anävndaren till rätt vy baserat på roll/grupp
@login_required
def redirect_user(request):
    return redirect('overview')
    
    
#gemensam översiktssida för både admin och vanlig användare
@login_required
def overview(request):
    if is_personal(request.user):
        base = 'base.html'
    else:
        base = 'user_base.html'
    return render(request, 'overview.html', {'base_template': base})

#personalsidor (läkare, sjuksköterskor m.fl.)
@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def create_referral(request):
    Grupp = Remiss._meta.get_field('mottagare_grupp').related_model
    Organisation = Grupp._meta.get_field('organisation').related_model
    Mall = Remiss._meta.get_field('mall').related_model

    organisationer = Organisation.objects.all()
    grupper = Grupp.objects.select_related('organisation').all()
    egna_grupper = request.user.grupper.select_related('organisation').all()
    mallar = Mall.objects.all()
    remisstyper = Remiss._meta.get_field('remisstyp').choices
    prioriteter = Remiss._meta.get_field('prioritet').choices

    context = {
        'organisationer': organisationer,
        'grupper': grupper,
        'egna_grupper': egna_grupper,
        'mallar': mallar,
        'remisstyper': remisstyper,
        'prioriteter': prioriteter,
        'form_data': request.POST if request.method == 'POST' else {},
    }

    if request.method == 'POST':
        action = request.POST.get('action', 'send')
        fornamn = request.POST.get('fornamn', '').strip()
        efternamn = request.POST.get('efternamn', '').strip()
        personnummer = request.POST.get('personnummer', '').strip()
        telefon = request.POST.get('telefon', '').strip()
        epost = request.POST.get('epost', '').strip()
        adress = request.POST.get('adress', '').strip()

        avsandare_grupp_id = request.POST.get('avsandare_grupp', '').strip()
        mottagare_grupp_id = request.POST.get('mottagare_grupp', '').strip()
        remisstyp = request.POST.get('remisstyp', '').strip()
        prioritet = request.POST.get('prioritet', '').strip()
        mall_id = request.POST.get('mall', '').strip()
        anledning = request.POST.get('anledning', '').strip()
        symtombeskrivning = request.POST.get('symtombeskrivning', '').strip()

        if not fornamn or not efternamn or not personnummer:
            context['error'] = 'Förnamn, efternamn och personnummer måste fyllas i.'
            return render(request, 'create_referral.html', context)

        # Normalisera + validera personnumret (ÅÅÅÅMMDD-XXXX). Patient.save()
        # räknar själv ut födelsedatum, så det behöver vi inte göra här.
        try:
            personnummer = normalisera(personnummer)
        except ValidationError as e:
            context['error'] = e.messages[0] if e.messages else 'Ogiltigt personnummer.'
            return render(request, 'create_referral.html', context)

        # Koppla till ett eventuellt patientkonto (samma normaliserade personnummer)
        konto = User.objects.filter(personnummer=personnummer).first()
        patient_defaults = {
            'fornamn': fornamn,
            'efternamn': efternamn,
            'telefon': telefon,
            'epost': epost,
            'adress': adress,
        }
        if konto:
            patient_defaults['konto'] = konto

        try:
            patient, _ = Patient.objects.update_or_create(
                personnummer=personnummer,
                defaults=patient_defaults,
            )
        except ValidationError as e:
            context['error'] = e.messages[0] if e.messages else 'Ogiltigt personnummer.'
            return render(request, 'create_referral.html', context)

        avsandare_grupp = (
            Grupp.objects.filter(id=int(avsandare_grupp_id)).first()
            if avsandare_grupp_id.isdigit()
            else egna_grupper.first()
        )
        mottagare_grupp = (
            Grupp.objects.filter(id=int(mottagare_grupp_id)).first()
            if mottagare_grupp_id.isdigit()
            else None
        )
        mall = (
            Mall.objects.filter(id=int(mall_id)).first()
            if mall_id.isdigit()
            else None
        )

        falt = {
            'avsandare_grupp': avsandare_grupp,
            'remisstyp': remisstyp,
            'anledning': anledning,
            'symtombeskrivning': symtombeskrivning,
            'mall': mall,
        }

        try:
            if action == 'draft':
                remiss = spara_utkast(
                    request.user,
                    patient,
                    mottagare_grupp=mottagare_grupp,
                    **falt,
                )
            else:
                if not mottagare_grupp:
                    context['error'] = 'Välj en mottagargrupp innan du skickar remissen.'
                    return render(request, 'create_referral.html', context)
                remiss = skicka_remiss(
                    request.user,
                    patient,
                    mottagare_grupp,
                    **falt,
                )

            if prioritet:
                remiss.prioritet = prioritet
                remiss.save(update_fields=['prioritet'])

            return redirect('my_referrals')
        except (EjBehorig, OgiltigStatus, ValueError, ValidationError) as e:
            context['error'] = str(e)

    return render(request, 'create_referral.html', context)

@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def my_referrals(request):
    return render(request, 'my_referrals.html')

@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def inbox(request):
    return render(request, 'inbox.html')

@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def waiting_list(request):
    return render(request, 'waiting_list.html')

#adminsidor (organisationsadmin och superuser)
def _users_sida(request, *, query='', skapa_form=None, oppna_modal=False,
                redigera_form=None, redigera_id=None):
    """Bygger användarlistan med en redigera-modal (formulär) per rad.

    redigera_form/redigera_id gör att en viss rads modal öppnas med felen synliga
    när en redigering misslyckats; övriga rader får ett färskt formulär.
    """
    organisation = request.user.organisation

    user_list = User.objects.filter(patient__isnull=True).order_by('first_name', 'last_name')
    if query:
        user_list = user_list.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(yrkesroll__icontains=query)
        )

    rader = []
    for u in user_list:
        if redigera_id == u.id and redigera_form is not None:
            form = redigera_form
        else:
            form = RedigeraAnvandareForm(instance=u, organisation=organisation)
        rader.append({'u': u, 'form': form})

    return render(request, 'users.html', {
        'rader': rader,
        'query': query,
        'skapa_form': skapa_form or SkapaAnvandareForm(organisation=organisation),
        'oppna_modal': oppna_modal,
        'oppna_redigera_id': redigera_id,
    })


@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def users(request):
    query = request.GET.get('q', '').strip()
    return _users_sida(request, query=query)

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def toggle_user_active(request, user_id):
    if request.method == 'POST':
        target_user = get_object_or_404(User, id=user_id)
        if target_user != request.user:
            target_user.is_active = not target_user.is_active
            target_user.save()
    return redirect('users')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def create_user(request):
    organisation = request.user.organisation

    if request.method == 'POST':
        form = SkapaAnvandareForm(request.POST, organisation=organisation)
        if form.is_valid():
            ny = form.save()
            logga(
                Aktivitet.Handelse.ANDRAD_AV_ADMIN,
                anvandare=request.user,
                beskrivning=f"Skapade kontot {ny.get_full_name() or ny.personnummer}",
                organisation=organisation,
                entitet=ny,
            )
            messages.success(request, f"Kontot för {ny.get_full_name() or ny.personnummer} skapades.")
            return redirect('users')
    else:
        form = SkapaAnvandareForm(organisation=organisation)

    # Vid fel: visa användarlistan igen med formuläret öppet och felen synliga
    return _users_sida(request, skapa_form=form, oppna_modal=True)

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def edit_user(request, user_id):
    target_user = get_object_or_404(User, id=user_id, patient__isnull=True)

    if request.method != 'POST':
        return redirect('users')

    form = RedigeraAnvandareForm(
        request.POST, instance=target_user, organisation=request.user.organisation
    )
    if form.is_valid():
        andrad = form.save()
        logga(
            Aktivitet.Handelse.ANDRAD_AV_ADMIN,
            anvandare=request.user,
            beskrivning=f"Redigerade kontot {andrad.get_full_name() or andrad.personnummer}",
            organisation=request.user.organisation,
            entitet=andrad,
        )
        messages.success(request, f"Kontot för {andrad.get_full_name() or andrad.personnummer} uppdaterades.")
        return redirect('users')

    # Vid fel: visa listan med just denna rads modal öppen och felen synliga
    return _users_sida(request, redigera_form=form, redigera_id=target_user.id)

def _groups_sida(request, *, skapa_form=None, oppna_modal=False,
                 redigera_form=None, redigera_id=None):
    """Bygger grupplistan med en redigera-modal per rad (och skapa-modalen)."""
    organisation = request.user.organisation

    if organisation is not None:
        grupp_list = Grupp.objects.filter(organisation=organisation).order_by('namn')
    else:
        grupp_list = Grupp.objects.all().order_by('organisation', 'namn')

    rader = []
    for g in grupp_list:
        if redigera_id == g.id and redigera_form is not None:
            form = redigera_form
        else:
            form = GruppForm(instance=g, organisation=g.organisation)
        rader.append({'g': g, 'form': form, 'har_remisser': g.mottagna_remisser.exists()})

    return render(request, 'groups.html', {
        'rader': rader,
        'skapa_form': skapa_form or GruppForm(organisation=organisation),
        'oppna_modal': oppna_modal,
        'oppna_redigera_id': redigera_id,
        'kan_skapa': organisation is not None,
    })


@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def groups(request):
    organisation = request.user.organisation

    if request.method == 'POST':
        # Superuser utan organisation kan inte skapa grupper (grupp kräver en org)
        if organisation is None:
            messages.error(request, "Ditt konto saknar organisation och kan därför inte skapa grupper.")
            return redirect('groups')
        form = GruppForm(request.POST, organisation=organisation)
        if form.is_valid():
            ny = form.save()
            logga(
                Aktivitet.Handelse.ANDRAD_AV_ADMIN,
                anvandare=request.user,
                beskrivning=f"Skapade gruppen {ny.namn}",
                organisation=organisation,
                entitet=ny,
            )
            messages.success(request, f"Gruppen \"{ny.namn}\" skapades.")
            return redirect('groups')
        return _groups_sida(request, skapa_form=form, oppna_modal=True)

    return _groups_sida(request)


@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def edit_group(request, group_id):
    organisation = request.user.organisation
    grupp = get_object_or_404(Grupp, id=group_id, organisation=organisation)

    if request.method != 'POST':
        return redirect('groups')

    form = GruppForm(request.POST, instance=grupp, organisation=organisation)
    if form.is_valid():
        andrad = form.save()
        logga(
            Aktivitet.Handelse.ANDRAD_AV_ADMIN,
            anvandare=request.user,
            beskrivning=f"Redigerade gruppen {andrad.namn}",
            organisation=organisation,
            entitet=andrad,
        )
        messages.success(request, f"Gruppen \"{andrad.namn}\" uppdaterades.")
        return redirect('groups')

    return _groups_sida(request, redigera_form=form, redigera_id=grupp.id)


@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def delete_group(request, group_id):
    organisation = request.user.organisation
    grupp = get_object_or_404(Grupp, id=group_id, organisation=organisation)

    if request.method != 'POST':
        return redirect('groups')

    # Grupper med remisser får inte raderas (skulle lämna remisser utan mottagare).
    if grupp.mottagna_remisser.exists():
        messages.error(
            request,
            f"Gruppen \"{grupp.namn}\" har remisser och kan inte tas bort. "
            "Inaktivera den i stället.",
        )
        return redirect('groups')

    namn = grupp.namn
    # Behåll aktivitetsloggen men lossa den från gruppen (grupp är PROTECT + nullable)
    Aktivitet.objects.filter(grupp=grupp).update(grupp=None)
    grupp.delete()
    logga(
        Aktivitet.Handelse.ANDRAD_AV_ADMIN,
        anvandare=request.user,
        beskrivning=f"Tog bort gruppen {namn}",
        organisation=organisation,
    )
    messages.success(request, f"Gruppen \"{namn}\" togs bort.")
    return redirect('groups')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def referral_templates(request):
    return render(request, 'referral_templates.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def activity(request):
    Aktivitet = User._meta.get_field('aktiviteter').related_model
    Grupp = Aktivitet._meta.get_field('grupp').related_model

    base_qs = Aktivitet.objects.select_related('anvandare', 'grupp', 'remiss').order_by('-tidpunkt')
    if getattr(request.user, 'organisation_id', None) and not request.user.is_superuser:
        base_qs = base_qs.filter(organisation_id=request.user.organisation_id)

    # Hämta de senaste 1000 händelserna som bas för filtrering
    recent_ids = list(base_qs.values_list('id', flat=True)[:1000])
    qs = base_qs.filter(id__in=recent_ids).order_by('-tidpunkt')
    total_count = len(recent_ids)

    query = request.GET.get('q', '').strip()
    selected_user = request.GET.get('user', '').strip()
    selected_event = request.GET.get('event', '').strip()
    selected_entity_type = request.GET.get('entity_type', '').strip()
    selected_group = request.GET.get('group', '').strip()
    selected_period = request.GET.get('period', '').strip()

    if query:
        qs = qs.filter(
            Q(handelse__icontains=query)
            | Q(entitetstyp__icontains=query)
            | Q(entitet_id__icontains=query)
            | Q(beskrivning__icontains=query)
            | Q(anvandare__first_name__icontains=query)
            | Q(anvandare__last_name__icontains=query)
            | Q(anvandare__email__icontains=query)
            | Q(anvandare__personnummer__icontains=query)
        )

    if selected_user.isdigit():
        qs = qs.filter(anvandare_id=int(selected_user))

    if selected_event:
        qs = qs.filter(handelse=selected_event)

    if selected_entity_type:
        qs = qs.filter(entitetstyp=selected_entity_type)

    if selected_group.isdigit():
        qs = qs.filter(grupp_id=int(selected_group))

    if selected_period == '24h':
        qs = qs.filter(tidpunkt__gte=timezone.now() - timedelta(hours=24))
    elif selected_period == '7d':
        qs = qs.filter(tidpunkt__gte=timezone.now() - timedelta(days=7))
    elif selected_period == '30d':
        qs = qs.filter(tidpunkt__gte=timezone.now() - timedelta(days=30))

    # Alternativ till rullgardinsmenyerna
    filter_users = User.objects.filter(
        id__in=base_qs.values_list('anvandare_id', flat=True)
    ).order_by('first_name', 'last_name')

    handelse_field = Aktivitet._meta.get_field('handelse')
    if handelse_field.choices:
        filter_events = list(handelse_field.choices)
    else:
        raw_events = (
            base_qs.exclude(handelse='')
            .values_list('handelse', flat=True)
            .distinct()
            .order_by('handelse')
        )
        filter_events = [(ev, ev) for ev in raw_events]

    filter_entity_types = (
        base_qs.exclude(entitetstyp='')
        .values_list('entitetstyp', flat=True)
        .distinct()
        .order_by('entitetstyp')
    )

    filter_groups = Grupp.objects.filter(
        id__in=base_qs.values_list('grupp_id', flat=True)
    )

    has_filters = any([
        query,
        selected_user,
        selected_event,
        selected_entity_type,
        selected_group,
        selected_period,
    ])

    return render(request, 'activity.html', {
        'activities': qs,
        'total_count': total_count,
        'query': query,
        'selected_user': selected_user,
        'selected_event': selected_event,
        'selected_entity_type': selected_entity_type,
        'selected_group': selected_group,
        'selected_period': selected_period,
        'filter_users': filter_users,
        'filter_events': filter_events,
        'filter_entity_types': filter_entity_types,
        'filter_groups': filter_groups,
        'has_filters': has_filters,
    })

#vanlig användare sida
@login_required
def user_overview(request):
    return render(request, 'user_overview.html')


#patientsidor
@login_required
@user_passes_test(is_patient, login_url='redirect_user')
def patient_create_referral(request):
    form = PatientremissForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            remiss = skicka_patientremiss(
                request.user,
                form.cleaned_data['organisation'],
                symtombeskrivning=form.cleaned_data['symtombeskrivning'],
                anledning=form.cleaned_data['anledning'],
            )
        except ValueError as fel:
            form.add_error(None, str(fel))
        else:
            messages.success(request, f'Din remiss {remiss.remissnummer} är skickad.')
            return redirect('patient_referrals')
    return render(request, 'patient_create_referral.html', {'form': form})


@login_required
@user_passes_test(is_patient, login_url='redirect_user')
def patient_referrals(request):
    remisser = patientens_remisser(request.user)
    return render(request, 'patient_referrals.html', {'remisser': remisser})


@login_required
@user_passes_test(is_patient, login_url='redirect_user')
def patient_referral_detail(request, remiss_id):
    # Bara patientens egna, skickade remisser. Andras ger 404 (sidan finns inte).
    remiss = get_object_or_404(
        Remiss.objects.exclude(status=Remiss.Status.UTKAST)
        .select_related('mottagare_grupp__organisation', 'avsandare'),
        pk=remiss_id,
        patient__konto=request.user,
    )
    oppna(remiss, request.user)  # loggas i aktivitetsloggen som "Öppnad"
    svar = remiss.svar.select_related('forfattare')
    return render(request, 'patient_referral_detail.html', {'remiss': remiss, 'svar': svar})

