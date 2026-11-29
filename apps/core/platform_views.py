"""Platform console: licence plate looks (the rest of the console lives in apps/console)."""
from django import forms
from django.contrib import messages
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .decorators import platform_required


# ── Licence plate looks ─────────────────────────────────────────────
from .models import PlateStyle  # noqa: E402


class PlateStyleForm(forms.ModelForm):
    class Meta:
        model = PlateStyle
        exclude = ('position',)
        widgets = {f: forms.TextInput(attrs={'type': 'color'}) for f in ('bg_color', 'text_color', 'border_color', 'band_color')}


@platform_required(perm='system')
def plates(request):
    return render(request, 'platform/plates.html', {'styles': PlateStyle.objects.all()})


@platform_required(perm='system')
def plate_edit(request, pk=None):
    style = get_object_or_404(PlateStyle, pk=pk) if pk else None
    form = PlateStyleForm(request.POST or None, request.FILES or None, instance=style)
    if request.method == 'POST' and form.is_valid():
        s = form.save(commit=False)
        if not style:
            s.position = (PlateStyle.objects.aggregate(m=Sum('position'))['m'] or 0) + 1
        s.save()
        messages.success(request, _('تم حفظ شكل اللوحة.'))
        return redirect('platform:plates')
    return render(request, 'platform/plate_form.html', {'form': form, 'style': form.instance, 'is_new': style is None})


@platform_required(perm='system')
@require_POST
def plate_preview(request):
    """Live preview fragment: renders the posted (unsaved) values."""
    form = PlateStyleForm(request.POST, instance=PlateStyle())
    form.is_valid()
    return render(request, 'platform/_plate_preview.html', {'style': form.instance})


@platform_required(perm='system')
@require_POST
def plate_toggle(request, pk):
    s = get_object_or_404(PlateStyle, pk=pk)
    s.is_active = not s.is_active
    s.save(update_fields=['is_active'])
    return redirect('platform:plates')
