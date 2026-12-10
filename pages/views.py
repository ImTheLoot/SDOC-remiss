from django.shortcuts import redirect, render
from django.contrib.auth.decorators import login_required, user_passes_test

#kontrollera roll/grupp
def is_admin(user):
    return user.is_superuser or user.groups.filter(name='admin_personal').exists()

#skicka anävndaren till rätt vy baserat på roll/grupp
@login_required
def redirect_user(request):
    return redirect('overview')
    
    
#gemensam översiktssida för både admin och vanlig användare
@login_required
def overview(request):
    if is_admin(request.user):
        base = 'base.html'
    else:
        base = 'user_base.html'
    return render(request, 'overview.html', {'base_template': base})

#admin sidor
@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def create_referral(request):
    return render(request, 'create_referral.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def my_referrals(request):
    return render(request, 'my_referrals.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def inbox(request):
    return render(request, 'inbox.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def waiting_list(request):
    return render(request, 'waiting_list.html')

@login_required
@user_passes_test(is_admin, login_url='redirect_user')
def users(request):
    return render(request, 'users.html')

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