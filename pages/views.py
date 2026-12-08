from django.shortcuts import render

# Create your views here.

def overview(request):
    return render(request, 'overview.html')

def create_referral(request):
    return render(request, 'create_referral.html')

def my_referrals(request):
    return render(request, 'my_referrals.html')

def inbox(request):
    return render(request, 'inbox.html')

def waiting_list(request):
    return render(request, 'waiting_list.html')

def users(request):
    return render(request, 'users.html')

def groups(request):
    return render(request, 'groups.html')

def referral_templates(request):
    return render(request, 'referral_templates.html')

def activity(request):
    return render(request, 'activity.html')