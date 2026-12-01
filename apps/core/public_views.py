"""The workshop's public page (/w/<slug>/): services, ratings and a booking form, no login. The owner manages it from one settings page."""
import re
from datetime import date

import qrcode
import qrcode.image.svg
from django import forms
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Avg, Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.customer_lang import customer_page
from apps.core.decorators import OWNER, workshop_required
from apps.customers import matching
from apps.customers.models import BookingRequest, Customer, Vehicle
from apps.workorders.models import ServiceRating
from .models import PublicService, Workshop

RESERVED_SLUGS = {'admin', 'api', 'static', 'media', 'login', 'register', 'platform', 'settings', 'www', 'app', 'test'}
BOOKINGS_PER_HOUR = 5     # per visitor address
MAX_SERVICES = 40


class PublicPageForm(forms.ModelForm):
    class Meta:
        model = Workshop
        fields = ('public_enabled', 'slug', 'public_about', 'public_hours', 'public_maps_url', 'show_reviews', 'valet_enabled', 'valet_fee')
        widgets = {'public_about': forms.Textarea(attrs={'rows': 4})}

    def clean_slug(self):
        s = (self.cleaned_data.get('slug') or '').strip().lower()
        if not s:
            return None
        if len(s) < 3 or s in RESERVED_SLUGS or not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', s):
            raise forms.ValidationError(_('الرابط حروف إنجليزية صغيرة وأرقام وشرطات فقط (3 أحرف على الأقل).'))
        if Workshop.objects.filter(slug=s).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_('هذا الرابط مستخدم، اختر غيره.'))
        return s

    def clean(self):
        d = super().clean()
        if d.get('public_enabled') and not d.get('slug'):
            self.add_error('slug', _('اكتب رابط الصفحة لتفعيلها.'))
        if d.get('valet_fee') is not None and d['valet_fee'] < 0:
            self.add_error('valet_fee', _('الرسوم لا تكون سالبة.'))
        return d


@workshop_required(roles=OWNER)
def public_settings(request):
    ws = request.workshop
    form = PublicPageForm(request.POST or None, instance=ws)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, _('تم حفظ إعدادات الصفحة العامة.'))
        return redirect('public_settings')
    url = request.build_absolute_uri(f'/w/{ws.slug}/') if ws.slug else ''
    qr = ''
    if url:
        import io
        buf = io.BytesIO()
        qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8).save(buf)
        qr = buf.getvalue().decode()
    return render(request, 'core/public_settings.html', {
        'form': form, 'services': PublicService.objects.filter(workshop=ws), 'url': url, 'qr_svg': qr})


@workshop_required(roles=OWNER)
@require_POST
def public_service_add(request):
    name = request.POST.get('name', '').strip()[:120]
    if not name:
        messages.error(request, _('اكتب اسم الخدمة.'))
    elif PublicService.objects.filter(workshop=request.workshop).count() >= MAX_SERVICES:
        messages.error(request, _('وصلت للحد الأقصى من الخدمات.'))
    else:
        last = PublicService.objects.filter(workshop=request.workshop).order_by('-position').first()
        PublicService.objects.create(workshop=request.workshop, name=name, price_text=request.POST.get('price_text', '').strip()[:60],
                                     position=(last.position + 1) if last else 0)
    return redirect('public_settings')


@workshop_required(roles=OWNER)
@require_POST
def public_service_delete(request, pk):
    get_object_or_404(PublicService, pk=pk, workshop=request.workshop).delete()
    return redirect('public_settings')


def _norm_plate(raw):
    return ''.join(ch for ch in (raw or '').upper() if ch.isalnum())[:20]


def _client_ip(request):
    return (request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip() or request.META.get('REMOTE_ADDR', ''))


def _same_phone(a, b):
    """The same number however it was typed (spaces, +, country code): the last eight digits."""
    a, b = (re.sub(r'\D', '', x or '')[-8:] for x in (a, b))
    return bool(a) and a == b


@customer_page()
def workshop_page(request, slug):
    ws = get_object_or_404(Workshop, slug=slug)
    if not ws.public_enabled or not ws.is_active or not ws.approved:
        raise Http404
    today = timezone.localdate()
    error = None
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()[:200]
        phone = request.POST.get('phone', '').strip()[:30]
        plate = _norm_plate(request.POST.get('plate'))
        note = request.POST.get('note', '').strip()[:200]
        try:
            when = date.fromisoformat(request.POST.get('preferred_date', ''))
        except ValueError:
            when = None
        key = f'pubbook:{ws.pk}:{_client_ip(request)}'
        if request.POST.get('website'):          # honeypot: only bots fill it
            return redirect(f'{request.path}?booked=1')
        if cache.get(key, 0) >= BOOKINGS_PER_HOUR:
            error = _('أرسلت عدة طلبات خلال الساعة الأخيرة. اتصل بنا مباشرة.')
        elif not name or len(re.sub(r'\D', '', phone)) < 7 or not plate or not when or when < today:
            error = _('أكمل الاسم ورقم الهاتف ورقم اللوحة واختر تاريخاً قادماً.')
        else:
            cache.set(key, cache.get(key, 0) + 1, 3600)
            v = Vehicle.objects.filter(workshop=ws, plate__iexact=plate).select_related('customer').first()
            extra = f'[{_("من صفحة الورشة")}] {name} · {phone}'
            differs = v is not None and not _same_phone(phone, v.customer.phone)
            if v is None:
                known = matching.by_phone(ws, phone)
                c = known[0] if known else Customer.objects.create(
                    workshop=ws, name=name, phone=phone, language=translation.get_language())
                v = Vehicle.objects.create(workshop=ws, customer=c, plate=plate)
                extra = f'[{_("من صفحة الورشة")}]'
            BookingRequest.objects.create(workshop=ws, vehicle=v, preferred_date=when, note=f'{extra} {note}'.strip()[:300],
                                          phone_differs=differs)
            return redirect(f'{request.path}?booked=1')
    ratings = ServiceRating.objects.filter(workshop=ws)
    agg = ratings.aggregate(avg=Avg('stars'), n=Count('id'))
    reviews = list(ratings.exclude(comment='').order_by('-created_at')[:6]) if ws.show_reviews else []
    return render(request, 'core/workshop_page.html', {
        'ws': ws, 'services': PublicService.objects.filter(workshop=ws), 'avg': agg['avg'], 'n': agg['n'] if ws.show_reviews else 0,
        'avg_show': round(agg['avg'], 1) if agg['avg'] and ws.show_reviews else None, 'reviews': reviews, 'error': error,
        'booked': request.GET.get('booked'), 'today': today, 'post': request.POST})
