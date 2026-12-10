from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required, user_passes_test

from django.contrib.auth import get_user_model
from django.db.models import Q

User = get_user_model()

from referrals.queries import patientens_remisser
from referrals.models import Remiss
from referrals.services import oppna, skicka_patientremiss

from .forms import PatientremissForm, SkapaAnvandareForm, RedigeraAnvandareForm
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
    return render(request, 'create_referral.html')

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

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def groups(request):
    return render(request, 'groups.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def referral_templates(request):
    return render(request, 'referral_templates.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def activity(request):
    return render(request, 'activity.html')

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

