import html
from datetime import timedelta
from io import BytesIO

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import ValidationError
from django.db.models import Case, IntegerField, Q, When
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import Grupp
from audit.logg import logga
from audit.models import Aktivitet
from referrals.models import Patient, Remiss, Remissmall
from referrals.queries import patientens_remisser
from referrals.services import (
    EjBehorig,
    OgiltigStatus,
    S,
    ar_avsandare,
    ar_mottagare,
    avvisa,
    begar_komplettering,
    besvara,
    komplettera,
    oppna,
    satt_pa_vantelista,
    satt_prioritet,
    skicka_patientremiss,
    skicka_remiss,
    skicka_utkast,
    spara_utkast,
    tilldela,
)

from accounts.personnummer import normalisera
from django.contrib.auth import login as auth_login

from .forms import (
    GruppForm,
    PatientremissForm,
    RedigeraAnvandareForm,
    RegistreringForm,
    RemissmallForm,
    SkapaAnvandareForm,
)

User = get_user_model()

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
    user = request.user
    personal = is_personal(user)
    ctx = {'base_template': 'base.html' if personal else 'user_base.html'}

    if personal:
        # Egna remisser (som avsändare)
        egna = Remiss.objects.filter(avsandare=user)
        ctx['drafts_count'] = egna.filter(status=S.UTKAST).count()

        # Inkorg: remisser man är mottagare för (samma regler som inbox-vyn)
        mottagna = Remiss.objects.exclude(status=S.UTKAST).filter(mottagare_grupp__isnull=False)
        if not user.is_superuser:
            mottagna = mottagna.filter(
                Q(handlaggare=user)
                | Q(mottagare_grupp__omdirigera_till=user)
                | Q(mottagare_grupp__medlemmar=user)
            ).distinct()
        ctx['inbox_count'] = mottagna.filter(
            status__in=[S.SKICKAD, S.LEVERERAD, S.OPPNAD, S.KOMPLETTERING]
        ).count()
        ctx['waiting_count'] = mottagna.filter(status=S.VANTELISTA).count()

        # Mina remisser per status (bara statusar som faktiskt förekommer)
        ctx['mina_per_status'] = [
            (label, egna.filter(status=value).count())
            for value, label in Remiss.Status.choices
            if egna.filter(status=value).exists()
        ]
    elif user.ar_patient:
        # Patient: räkna de egna remisserna
        ctx['drafts_count'] = patientens_remisser(user).count()

    return render(request, 'overview.html', ctx)


# Självregistrering: en ny patient skapar ett eget konto och loggas in direkt.
def register(request):
    if request.user.is_authenticated:
        return redirect('overview')

    if request.method == 'POST':
        form = RegistreringForm(request.POST)
        if form.is_valid():
            user = form.save()
            auth_login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, "Välkommen! Ditt konto är skapat.")
            return redirect('overview')
    else:
        form = RegistreringForm()

    return render(request, 'register.html', {'form': form})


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

    # Varje malls frågor (falt) som en {mall_id: [fält...]}-karta, så att sidan
    # kan rita upp rätt frågor när man väljer en mall.
    mallar_falt = {str(m.id): m.falt for m in mallar}

    context = {
        'organisationer': organisationer,
        'grupper': grupper,
        'egna_grupper': egna_grupper,
        'mallar': mallar,
        'mallar_falt': mallar_falt,
        'remisstyper': remisstyper,
        'prioriteter': prioriteter,
        'form_data': request.POST if request.method == 'POST' else {},
        # Inskickade mallsvar, så fälten kan återfyllas om formuläret laddas om
        'mall_svar': (
            {k[3:]: v for k, v in request.POST.items() if k.startswith('mf_')}
            if request.method == 'POST' else {}
        ),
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

        # Svaren på mallens frågor samlas i mall_data (nyckel = fältets 'namn').
        if mall:
            mall_data = {}
            for f in mall.falt:
                namn = f.get('namn')
                if not namn:
                    continue
                if f.get('typ') == 'kryssruta':
                    mall_data[namn] = bool(request.POST.get(f'mf_{namn}'))
                else:
                    varde = request.POST.get(f'mf_{namn}', '').strip()
                    if varde:
                        mall_data[namn] = varde
            falt['mall_data'] = mall_data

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

def _remissnummer(remiss):
    year = remiss.skapad.year if remiss.skapad else timezone.now().year
    rid = f"{remiss.id:05d}" if isinstance(remiss.id, int) else str(remiss.id)[:8]
    return f"REM-{year}-{rid}"


@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def my_referrals(request):
    active_tab = request.GET.get('tab', 'alla').strip()
    query = request.GET.get('q', '').strip()

    base_qs = (
        Remiss.objects.select_related(
            'patient',
            'avsandare',
            'avsandare_grupp__organisation',
            'mottagare_grupp__organisation',
            'handlaggare',
        )
        .filter(avsandare=request.user)
        .annotate(sorteringstid=Coalesce('skickad', 'skapad'))
        .order_by('-sorteringstid')
    )

    tab_filters = {
        'alla': None,
        'utkast': [S.UTKAST],
        'skickade': ['skickad', 'levererad', 'oppnad', 'komplettering', 'vantelista'],
        'besvarade': ['besvarad', 'avvisad'],
    }
    if active_tab not in tab_filters:
        active_tab = 'alla'

    qs = base_qs
    if tab_filters[active_tab] is not None:
        qs = qs.filter(status__in=tab_filters[active_tab])

    if query:
        qs = qs.filter(
            Q(patient__fornamn__icontains=query)
            | Q(patient__efternamn__icontains=query)
            | Q(patient__personnummer__icontains=query)
            | Q(anledning__icontains=query)
            | Q(symtombeskrivning__icontains=query)
        )

    remisser = list(qs)
    for r in remisser:
        r.ref_nummer = _remissnummer(r)

    return render(request, 'my_referrals.html', {
        'remisser': remisser,
        'active_tab': active_tab,
        'query': query,
    })


def _hamta_remiss_detaljer(request, remiss_id):
    remiss = get_object_or_404(
        Remiss.objects.select_related(
            'patient',
            'avsandare',
            'avsandare_grupp__organisation',
            'mottagare_grupp__organisation',
            'handlaggare',
            'mall',
        ),
        pk=remiss_id,
    )

    har_atkomst = (
        request.user.is_superuser
        or remiss.avsandare_id == request.user.pk
        or ar_mottagare(remiss, request.user)
    )
    if not har_atkomst:
        raise Http404("Du saknar behörighet att visa denna remiss.")

    mall_data = remiss.mall_data if isinstance(remiss.mall_data, dict) else {}
    tidigare_atgarder = mall_data.get('tidigare_atgarder') or ''
    # Översätt fältnycklarna till mallens etiketter (frågetexter) när det går.
    etiketter = {}
    if remiss.mall_id:
        etiketter = {
            f.get('namn'): f.get('etikett') or f.get('namn')
            for f in remiss.mall.falt if isinstance(f, dict) and f.get('namn')
        }
    strukturerade_falt = [
        (etiketter.get(k, k), v)
        for k, v in mall_data.items()
        if k != 'tidigare_atgarder' and v not in (None, '', False)
    ]

    aktiviteter = (
        Aktivitet.objects.select_related('anvandare', 'grupp')
        .filter(remiss=remiss)
        .order_by('tidpunkt')
    )

    avsandare_org = getattr(remiss.avsandare_grupp, 'organisation', None) if remiss.avsandare_grupp else None
    mottagare_org = getattr(remiss.mottagare_grupp, 'organisation', None) if remiss.mottagare_grupp else None

    # Svar (bedömning, komplettering, avvisning) i kronologisk ordning
    svar_lista = (
        remiss.svar.select_related('forfattare').order_by('skapad')
    )

    # Vad den inloggade får göra med remissen just nu (speglar reglerna i services)
    mottagare = ar_mottagare(remiss, request.user)
    avsandare = ar_avsandare(remiss, request.user)
    status = remiss.status
    kan_tilldela_satt = {S.LEVERERAD, S.OPPNAD, S.KOMPLETTERING, S.VANTELISTA}
    kan_svara_satt = {S.OPPNAD, S.VANTELISTA}

    handlaggar_alternativ = (
        remiss.mottagare_grupp.medlemmar.filter(is_active=True).order_by('first_name', 'last_name')
        if remiss.mottagare_grupp_id else User.objects.none()
    )

    return {
        'remiss': remiss,
        'ref_nummer': _remissnummer(remiss),
        'avsandare_text': str(avsandare_org or remiss.avsandare_grupp or remiss.avsandare or '—'),
        'mottagare_text': str(mottagare_org or '—'),
        'malgrupp_text': str(remiss.mottagare_grupp or '—'),
        'tidigare_atgarder': tidigare_atgarder,
        'strukturerade_falt': strukturerade_falt,
        'aktiviteter': aktiviteter,
        'svar_lista': svar_lista,
        'kan_skicka_utkast': status == S.UTKAST and remiss.avsandare_id == request.user.pk,
        # Handläggning (mottagarens åtgärder)
        'ar_mottagare': mottagare,
        'handlaggar_alternativ': handlaggar_alternativ,
        'prioritet_val': Remiss.Prioritet.choices,
        'kan_tilldela': mottagare and status in kan_tilldela_satt,
        'kan_prioritera': mottagare and status in kan_tilldela_satt,
        'kan_vantelista': mottagare and status == S.OPPNAD,
        'kan_svara': mottagare and status in kan_svara_satt,
        'kan_komplettera': avsandare and status == S.KOMPLETTERING,
    }


@login_required
def referral_detail(request, remiss_id):
    # Mottagaren som öppnar en levererad remiss markerar den som öppnad (loggas).
    remiss = get_object_or_404(Remiss, pk=remiss_id)
    if ar_mottagare(remiss, request.user) and remiss.status != S.UTKAST:
        try:
            oppna(remiss, request.user)
        except (EjBehorig, OgiltigStatus):
            pass

    ctx = _hamta_remiss_detaljer(request, remiss_id)
    ctx['back_url'] = reverse('inbox') if request.GET.get('from') == 'inbox' else reverse('my_referrals')
    return render(request, 'referral_detail.html', ctx)


# Vilka åtgärder som finns och hur de anropas. text/handlaggare/prioritet läses
# från POST beroende på åtgärd.
@login_required
def referral_action(request, remiss_id):
    if request.method != 'POST':
        return redirect('referral_detail', remiss_id=remiss_id)

    remiss = get_object_or_404(Remiss, pk=remiss_id)
    atgard = request.POST.get('atgard', '')
    anvandare = request.user

    try:
        if atgard == 'ta_arendet':
            tilldela(remiss, anvandare, anvandare)
        elif atgard == 'tilldela':
            hid = request.POST.get('handlaggare', '').strip()
            ny = User.objects.filter(pk=int(hid)).first() if hid.isdigit() else None
            tilldela(remiss, anvandare, ny)
        elif atgard == 'prioritet':
            satt_prioritet(remiss, anvandare, request.POST.get('prioritet', '').strip())
        elif atgard == 'vantelista':
            satt_pa_vantelista(remiss, anvandare, request.POST.get('text', ''))
        elif atgard == 'besvara':
            besvara(remiss, anvandare, request.POST.get('text', ''))
        elif atgard == 'avvisa':
            avvisa(remiss, anvandare, request.POST.get('text', ''))
        elif atgard == 'begar_komplettering':
            begar_komplettering(remiss, anvandare, request.POST.get('text', ''))
        elif atgard == 'komplettera':
            komplettera(remiss, anvandare, request.POST.get('text', ''))
        else:
            messages.error(request, 'Okänd åtgärd.')
            return redirect('referral_detail', remiss_id=remiss_id)

        messages.success(request, 'Åtgärden genomfördes.')
        return redirect('referral_detail', remiss_id=remiss_id)
    except (EjBehorig, OgiltigStatus, ValueError, ValidationError) as e:
        ctx = _hamta_remiss_detaljer(request, remiss_id)
        ctx['back_url'] = reverse('inbox') if request.GET.get('from') == 'inbox' else reverse('my_referrals')
        ctx['action_error'] = str(e)
        return render(request, 'referral_detail.html', ctx)

@login_required
def send_draft(request, remiss_id):
    if request.method != 'POST':
        return redirect('referral_detail', remiss_id=remiss_id)

    remiss = get_object_or_404(Remiss, pk=remiss_id)
    try:
        skicka_utkast(remiss, request.user)
        return redirect('referral_detail', remiss_id=remiss.id)
    except (EjBehorig, OgiltigStatus, ValueError, ValidationError) as e:
        ctx = _hamta_remiss_detaljer(request, remiss_id)
        ctx['back_url'] = reverse('my_referrals')
        ctx['action_error'] = str(e)
        return render(request, 'referral_detail.html', ctx)

@login_required
def referral_pdf(request, remiss_id):
    ctx = _hamta_remiss_detaljer(request, remiss_id)
    remiss = ctx['remiss']
    ref_nr = ctx['ref_nummer']

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        return render(request, 'referral_print.html', ctx)

    def esc(val):
        if val in (None, ''):
            return '—'
        return html.escape(str(val)).replace('\n', '<br/>')

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=ref_nr,
    )

    s_title = ParagraphStyle('title', fontName='Helvetica-Bold', fontSize=18, textColor=colors.HexColor('#0f172a'))
    s_ref = ParagraphStyle('ref', fontName='Helvetica', fontSize=10, textColor=colors.HexColor('#64748b'), alignment=2)
    s_meta = ParagraphStyle('meta', fontName='Helvetica', fontSize=8.5, textColor=colors.HexColor('#64748b'))
    s_section = ParagraphStyle('section', fontName='Helvetica-Bold', fontSize=8.5, textColor=colors.HexColor('#64748b'), spaceBefore=10, spaceAfter=4)
    s_label = ParagraphStyle('label', fontName='Helvetica-Bold', fontSize=9, textColor=colors.HexColor('#64748b'))
    s_value = ParagraphStyle('value', fontName='Helvetica', fontSize=9.5, textColor=colors.HexColor('#0f172a'), leading=13)

    story = []

    header_tbl = Table([[Paragraph('REMISS', s_title), Paragraph(esc(ref_nr), s_ref)]], colWidths=[110 * mm, 60 * mm])
    header_tbl.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    story.append(header_tbl)
    story.append(HRFlowable(width='100%', thickness=1.5, color=colors.HexColor('#0f172a'), spaceBefore=6, spaceAfter=6))

    meta_parts = [f"Status: {remiss.get_status_display() or remiss.status}"]
    if remiss.skapad:
        meta_parts.append(f"Skapad {timezone.localtime(remiss.skapad).strftime('%Y-%m-%d %H:%M')}")
    if remiss.skickad:
        meta_parts.append(f"Skickad {timezone.localtime(remiss.skickad).strftime('%Y-%m-%d %H:%M')}")
    story.append(Paragraph(esc(' · '.join(meta_parts)), s_meta))
    story.append(Spacer(1, 6))

    def add_kv_section(title, pairs):
        story.append(HRFlowable(width='100%', thickness=0.5, color=colors.HexColor('#e2e8f0'), spaceBefore=6, spaceAfter=2))
        story.append(Paragraph(esc(title), s_section))
        rows = [[Paragraph(esc(k), s_label), Paragraph(esc(v), s_value)] for k, v in pairs]
        tbl = Table(rows, colWidths=[48 * mm, 122 * mm])
        tbl.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        story.append(tbl)

    def add_text_section(title, text):
        story.append(HRFlowable(width='100%', thickness=0.5, color=colors.HexColor('#e2e8f0'), spaceBefore=6, spaceAfter=2))
        story.append(Paragraph(esc(title), s_section))
        story.append(Paragraph(esc(text), s_value))

    add_kv_section('ROUTNING', [
        ('Avsändare', ctx['avsandare_text']),
        ('Mottagare', ctx['mottagare_text']),
        ('Målgrupp', ctx['malgrupp_text']),
        ('Remisstyp', remiss.get_remisstyp_display() or remiss.remisstyp),
    ])

    p = remiss.patient
    add_kv_section('PATIENT', [
        ('Namn', f"{p.fornamn} {p.efternamn}".strip()),
        ('Personnummer', p.personnummer),
        ('Födelsedatum', p.fodelsedatum.strftime('%Y-%m-%d') if p.fodelsedatum else '—'),
        ('Telefon', p.telefon),
        ('E-post', p.epost),
        ('Adress', p.adress),
    ])

    add_text_section('ANLEDNING TILL REMISS', remiss.anledning)
    add_text_section('SYMTOMBESKRIVNING', remiss.symtombeskrivning)
    if ctx['tidigare_atgarder']:
        add_text_section('TIDIGARE ÅTGÄRDER', ctx['tidigare_atgarder'])
    if ctx['strukturerade_falt']:
        add_kv_section('STRUKTURERADE FÄLT', ctx['strukturerade_falt'])

    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{ref_nr}.pdf"'
    return response

@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def inbox(request):
    Grupp = Remiss._meta.get_field('mottagare_grupp').related_model

    # Grupper som användaren har tillgång till i gruppväljaren
    if request.user.is_superuser:
        valbara_grupper = Grupp.objects.all()
    else:
        valbara_grupper = Grupp.objects.filter(
            Q(medlemmar=request.user) | Q(omdirigera_till=request.user)
        ).distinct()

    base_qs = (
        Remiss.objects.select_related(
            'patient',
            'avsandare',
            'avsandare_grupp',
            'mottagare_grupp',
            'handlaggare',
        )
        .exclude(status=S.UTKAST)
        .filter(mottagare_grupp__isnull=False)
        .annotate(
            sorteringstid=Coalesce('levererad', 'skickad', 'skapad'),
            prio_order=Case(
                When(prioritet='1', then=1),
                When(prioritet='2', then=2),
                When(prioritet='3', then=3),
                default=4,
                output_field=IntegerField(),
            ),
        )
    )

    # Matchar referrals.services.ar_mottagare
    if not request.user.is_superuser:
        base_qs = base_qs.filter(
            Q(handlaggare=request.user)
            | Q(mottagare_grupp__omdirigera_till=request.user)
            | Q(mottagare_grupp__medlemmar=request.user)
        ).distinct()

    # Handläggaralternativ till filtret
    handlaggare_list = User.objects.filter(
        id__in=base_qs.exclude(handlaggare__isnull=True).values_list('handlaggare_id', flat=True)
    ).distinct().order_by('first_name', 'last_name')

    prioriteter = Remiss._meta.get_field('prioritet').choices

    # Läs filter och aktiv flik från URL
    selected_group = request.GET.get('grupp', '').strip()
    active_tab = request.GET.get('tab', 'inkomna').strip()
    query = request.GET.get('q', '').strip()
    selected_handlaggare = request.GET.get('handlaggare', '').strip()
    selected_priority = request.GET.get('prioritet', '').strip()
    selected_date = request.GET.get('datum', '').strip()
    selected_sort = request.GET.get('sort', 'nyast').strip()

    tab_statuses = {
        'inkomna': ['skickad', 'levererad'],
        'pagaende': ['oppnad', 'komplettering'],
        'vantelista': ['vantelista'],
        'besvarade': ['besvarad', 'avvisad'],
    }
    if active_tab not in tab_statuses:
        active_tab = 'inkomna'

    qs = base_qs.filter(status__in=tab_statuses[active_tab])

    if selected_group.isdigit():
        qs = qs.filter(mottagare_grupp_id=int(selected_group))

    if selected_handlaggare == 'unassigned':
        qs = qs.filter(handlaggare__isnull=True)
    elif selected_handlaggare.isdigit():
        qs = qs.filter(handlaggare_id=int(selected_handlaggare))

    if selected_priority:
        qs = qs.filter(prioritet=selected_priority)

    now = timezone.now()
    if selected_date == 'idag':
        start_of_day = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
        qs = qs.filter(sorteringstid__gte=start_of_day)
    elif selected_date == '7d':
        qs = qs.filter(sorteringstid__gte=now - timedelta(days=7))
    elif selected_date == '30d':
        qs = qs.filter(sorteringstid__gte=now - timedelta(days=30))

    if query:
        qs = qs.filter(
            Q(patient__fornamn__icontains=query)
            | Q(patient__efternamn__icontains=query)
            | Q(patient__personnummer__icontains=query)
            | Q(anledning__icontains=query)
            | Q(symtombeskrivning__icontains=query)
            | Q(avsandare__first_name__icontains=query)
            | Q(avsandare__last_name__icontains=query)
        )

    if selected_sort == 'aldst':
        qs = qs.order_by('sorteringstid')
    elif selected_sort == 'prioritet':
        qs = qs.order_by('prio_order', '-sorteringstid')
    else:
        selected_sort = 'nyast'
        qs = qs.order_by('-sorteringstid')

    return render(request, 'inbox.html', {
        'remisser': qs,
        'valbara_grupper': valbara_grupper,
        'selected_group': selected_group,
        'active_tab': active_tab,
        'query': query,
        'handlaggare_list': handlaggare_list,
        'selected_handlaggare': selected_handlaggare,
        'prioriteter': prioriteter,
        'selected_priority': selected_priority,
        'selected_date': selected_date,
        'selected_sort': selected_sort,
    })
@login_required
@user_passes_test(is_personal, login_url='redirect_user')
def waiting_list(request):
    # Remisser som mottagaren har lagt på väntelista (patienten väntar på besök).
    qs = (
        Remiss.objects.select_related('patient', 'avsandare', 'avsandare_grupp',
                                       'mottagare_grupp', 'handlaggare')
        .filter(status=S.VANTELISTA)
    )
    # Samma åtkomstregler som inkorgen: bara remisser man är mottagare för.
    if not request.user.is_superuser:
        qs = qs.filter(
            Q(handlaggare=request.user)
            | Q(mottagare_grupp__omdirigera_till=request.user)
            | Q(mottagare_grupp__medlemmar=request.user)
        ).distinct()

    qs = qs.annotate(
        prio_order=Case(
            When(prioritet='1', then=1),
            When(prioritet='2', then=2),
            When(prioritet='3', then=3),
            default=4,
            output_field=IntegerField(),
        ),
    ).order_by('prio_order', 'uppdaterad')  # högst prio först, sedan de som väntat längst

    remisser = list(qs)
    for r in remisser:
        r.ref_nummer = _remissnummer(r)

    return render(request, 'waiting_list.html', {'remisser': remisser})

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
    organisation = request.user.organisation

    if request.method == 'POST':
        if organisation is None:
            messages.error(request, "Ditt konto saknar organisation och kan därför inte skapa mallar.")
            return redirect('referral_templates')
        form = RemissmallForm(request.POST, organisation=organisation)
        if form.is_valid():
            ny = form.save()
            logga(
                Aktivitet.Handelse.ANDRAD_AV_ADMIN,
                anvandare=request.user,
                beskrivning=f"Skapade remissmallen {ny.namn}",
                organisation=organisation,
                entitet=ny,
            )
            messages.success(request, f"Mallen \"{ny.namn}\" skapades.")
            return redirect('referral_templates')
        oppna_modal = True
    else:
        form = RemissmallForm(organisation=organisation)
        oppna_modal = False

    if organisation is not None:
        mallar = Remissmall.objects.filter(organisation=organisation).order_by('namn')
    else:
        mallar = Remissmall.objects.all().order_by('organisation', 'namn')

    return render(request, 'referral_templates.html', {
        'mallar': mallar,
        'skapa_form': form,
        'oppna_modal': oppna_modal,
        'kan_skapa': organisation is not None,
    })


@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def delete_template(request, mall_id):
    organisation = request.user.organisation
    mall = get_object_or_404(Remissmall, id=mall_id, organisation=organisation)

    if request.method != 'POST':
        return redirect('referral_templates')

    # Remisser pekar på mallen med PROTECT. En använd mall får inte raderas –
    # inaktivera den i stället så den inte går att välja för nya remisser.
    if Remiss.objects.filter(mall=mall).exists():
        messages.error(
            request,
            f"Mallen \"{mall.namn}\" används av remisser och kan inte tas bort. "
            "Inaktivera den i stället.",
        )
        return redirect('referral_templates')

    namn = mall.namn
    mall.delete()
    logga(
        Aktivitet.Handelse.ANDRAD_AV_ADMIN,
        anvandare=request.user,
        beskrivning=f"Tog bort remissmallen {namn}",
        organisation=organisation,
    )
    messages.success(request, f"Mallen \"{namn}\" togs bort.")
    return redirect('referral_templates')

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

