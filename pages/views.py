from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required, user_passes_test

from django.contrib.auth import get_user_model
from django.db.models import Q

User = get_user_model()

from referrals.queries import patientens_remisser
from referrals.models import Remiss
from referrals.services import oppna, skicka_patientremiss

from .forms import PatientremissForm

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
@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def users(request):
    query = request.GET.get('q', '').strip()
    user_list = User.objects.filter(patient__isnull=True).order_by('first_name', 'last_name')

    if query:
        user_list = user_list.filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(yrkesroll__icontains=query)
        )

    return render(request, 'users.html', {
        'users': user_list,
        'query': query,
    })

@login_required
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
    return render(request, 'create_user.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def edit_user(request, user_id):
    target_user = get_object_or_404(User, id=user_id)
    return render(request, 'edit_user.html', {'target_user': target_user})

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

