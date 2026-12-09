from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from .forms import FieldFormSet, SectionFormSet, TemplateForm
from .models import Section, Template


def admin_required(view):
    """Mallar hanteras av verksamhetsadmin (eller superuser)."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_superuser or request.user.ar_verksamhetsadmin):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def _mallar(user):
    """Verksamhetsadmin ser bara sin egen verksamhets mallar."""
    qs = Template.objects.all()
    return qs if user.is_superuser else qs.filter(verksamhet_id=user.verksamhet_id)


@admin_required
def template_list(request):
    return render(request, "remisstemplates/template_list.html", {"templates": _mallar(request.user)})


@admin_required
def template_new(request):
    form = TemplateForm(request.POST or None)
    if form.is_valid():
        t = form.save(commit=False)
        t.verksamhet = request.user.verksamhet
        t.save()
        return redirect("remisstemplates:edit", t.pk)
    return render(request, "remisstemplates/template_edit.html", {"form": form, "formset": None})


@admin_required
def template_edit(request, pk):
    t = get_object_or_404(_mallar(request.user), pk=pk)
    form = TemplateForm(request.POST or None, instance=t)
    formset = SectionFormSet(request.POST or None, instance=t, prefix="sections")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        form.save()
        formset.save()
        return redirect("remisstemplates:edit", t.pk)
    return render(request, "remisstemplates/template_edit.html",
                  {"template": t, "form": form, "formset": formset})


@admin_required
def section_edit(request, pk, sid):
    section = get_object_or_404(Section, pk=sid, template__in=_mallar(request.user), template_id=pk)
    formset = FieldFormSet(request.POST or None, instance=section, prefix="fields")
    if request.method == "POST" and formset.is_valid():
        formset.save()
        return redirect("remisstemplates:section", pk, sid)
    return render(request, "remisstemplates/section_edit.html",
                  {"template": section.template, "section": section, "formset": formset})
