from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.audit import log as audit
from apps.core.dates import day_range
from apps.accounts.perms import can_manage, require
from apps.core.decorators import workshop_required
from apps.finance.models import Cashbox, Entry
from apps.finance.services import ensure_cashboxes
from apps.accounts.models import User
from apps.workorders.models import WorkOrder, release_technician

from . import services
from .forms import EmployeeForm, TechnicianForm
from .models import Advance, Employee, Incentive, Payslip
from .services import PayrollError

# Pay and staff money are owner-only for now; who else may see them is decided with the permissions work.
ZERO = Decimal('0')


def _date(raw, default=None):
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        return default


def _month(request):
    d = _date((request.GET.get('month') or '') + '-01', None)
    if not d:
        t = timezone.localdate()
        d = date(t.year, t.month, 1)
    return d, date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _cost(ws, start, end, exclude=()):
    """Staff cost booked in [start, end): basic pay + bonuses - deductions (all taken from the ledger)."""
    return (Entry.objects.filter(workshop=ws, kind__in=('salary', 'bonus', 'deduction'), date__gte=start, date__lt=end)
            .exclude(employee__in=exclude)
            .aggregate(s=Sum('employee_amount'))['s'] or ZERO)


def _accounts(ws):
    """The workshop's sign-in accounts, without the deleted ones."""
    return User.objects.filter(workshop=ws).exclude(username__startswith=User.DELETED_PREFIX)


def _people(ws):
    """Employee files that were not deleted: what every list and picker shows (reports and history use them all)."""
    return Employee.objects.filter(workshop=ws, deleted_at__isnull=True)


def _boxes(ws):
    ensure_cashboxes(ws.pk)
    return Cashbox.objects.filter(workshop=ws, is_active=True)


def _emp(request, pk):
    return get_object_or_404(_people(request.workshop), pk=pk)


def _fail(request, exc):
    messages.error(request, str(exc))


# ── employees ────────────────────────────────────────────────────────────────

@workshop_required
def home(request):
    ws = request.workshop
    start, end = _month(request)
    tech_files = Employee.objects.filter(workshop=ws, user__role='technician')
    emps = list(_people(ws).exclude(pk__in=tech_files))
    bal = dict(Entry.objects.filter(workshop=ws, employee__isnull=False).values_list('employee').annotate(s=Sum('employee_amount')))
    adv = dict(Advance.objects.filter(workshop=ws, status='pending').exclude(employee__in=tech_files)
               .values_list('employee').annotate(s=Sum('amount')))
    rows = [(e, bal.get(e.pk, ZERO), adv.get(e.pk, ZERO)) for e in emps]
    return render(request, 'payroll/employees.html', {
        'rows': rows, 'month': start, 'cost': _cost(ws, start, end, exclude=tech_files),
        'no_file': _accounts(ws).filter(role__in=User.OFFICE_ROLES, employee_file__isnull=True), 'advances_total': sum(adv.values(), ZERO),
        'owed': sum((b for _e, b, _a in rows if b > 0), ZERO),
        'active': sum(1 for e in emps if e.is_active)})


def _save_person(request, form_class, pk, back, templates_ctx):
    """One person's file + sign-in account. `form_class.role` decides which page this is; each page only opens its own people."""
    ws, role = request.workshop, form_class.role
    emp = account = None
    if pk:
        emp = _emp(request, pk)
        if bool(emp.user and emp.user.role == 'technician') != (role == 'technician'):
            raise Http404
    elif (request.GET.get('account') or '').isdigit():
        roles = (role,) if role == 'technician' else User.OFFICE_ROLES
        account = get_object_or_404(_accounts(ws), pk=request.GET['account'], role__in=roles, employee_file__isnull=True)
    initial = {'name': account.display_name(), 'phone': account.phone} if account else {}
    if role == 'technician' and not (emp or account):
        require(request.user, 'users.manage')      # a new technician is a new sign-in account
    form = form_class(request.POST or None, instance=emp, account=account, initial=initial, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        e = form.save(commit=False)
        e.workshop = ws
        e.save()
        had = bool(form.account)
        user = form.apply_access(e)
        audit(request, 'employee_save', e.name, e.get_pay_type_display())
        if user and not had:
            audit(request, 'team_add', user.display_name(), user.role)
            messages.success(request, _('أُنشئ حساب الدخول «%(u)s». سلّمه اسم المستخدم وكلمة المرور.') % {'u': user.username})
            if user.role in User.OFFICE_ROLES:
                messages.info(request, _('الحساب بلا صلاحيات حتى الآن: حددها ثم احفظ.'))
                return redirect(f"{reverse('permissions')}?u={user.pk}")
        return redirect(back)
    return render(request, 'payroll/employee_form.html', dict(templates_ctx, form=form, emp=emp, back=reverse(back),
                                                             is_tech=role == 'technician'))


@workshop_required
def employee_save(request, pk=None):
    return _save_person(request, EmployeeForm, pk, 'payroll:home', {'title': _('تعديل موظف') if pk else _('موظف جديد')})


@workshop_required
def technician_save(request, pk=None):
    return _save_person(request, TechnicianForm, pk, 'payroll:technicians', {'title': _('تعديل فني') if pk else _('فني جديد')})


def _managed_account(request, pk):
    """A sign-in account of this workshop that the person asking may change (never the owner's or their own)."""
    u = get_object_or_404(_accounts(request.workshop), pk=pk, role__in=User.OFFICE_ROLES + ('technician',))
    if not can_manage(request.user, u):
        raise PermissionDenied
    return u


@workshop_required
@require_POST
def account_toggle(request, pk):
    """Suspend / re-activate a staff sign-in account. Owner accounts are never touched."""
    u = _managed_account(request, pk)
    u.is_active = not u.is_active
    u.save(update_fields=['is_active'])
    audit(request, 'team_toggle', u.display_name(), 'active' if u.is_active else 'suspended')
    back = 'payroll:technician' if u.role == 'technician' else 'payroll:employee'
    file = Employee.objects.filter(user=u).first()
    if file:
        return redirect(back + '_edit', file.pk)
    return redirect('payroll:technicians' if u.role == 'technician' else 'payroll:home')


@workshop_required
@require_POST
def account_delete(request, pk):
    """Delete a staff sign-in account (never an owner's). An office employee stays, now without sign-in.
    A technician *is* the account, so for them this deletes the technician."""
    u = _managed_account(request, pk)
    file = Employee.objects.filter(user=u).first()
    if u.role == 'technician':
        if file:
            return _delete_person(request, file)
        name = u.display_name()
        release_technician(u)
        u.delete_account()
        audit(request, 'account_delete', name)
        messages.success(request, _('حُذف الفني «%(n)s».') % {'n': name})
        return redirect('payroll:technicians')
    name, username = u.display_name(), u.username
    if file:
        file.user = None
        file.save(update_fields=['user'])
    u.delete_account()
    audit(request, 'account_delete', name, username)
    messages.success(request, _('حُذف حساب الدخول «%(u)s» فقط، والموظف ما زال موجوداً.') % {'u': username})
    return redirect('payroll:employee_edit', file.pk) if file else redirect('payroll:home')


def _delete_person(request, emp):
    technician, name = bool(emp.user and emp.user.role == 'technician'), emp.name
    try:
        services.delete_person(emp)
    except PayrollError as exc:
        _fail(request, exc)
        return redirect('payroll:technician_edit' if technician else 'payroll:employee_edit', emp.pk)
    audit(request, 'employee_delete', name)
    messages.success(request, (_('حُذف الفني «%(n)s».') if technician else _('حُذف الموظف «%(n)s».')) % {'n': name})
    return redirect('payroll:technicians' if technician else 'payroll:home')


@workshop_required
@require_POST
def employee_delete(request, pk):
    emp = _emp(request, pk)
    # deleting a person deletes their sign-in account, so it needs the same right as deleting the account
    if emp.user and request.user.role != 'owner' and not can_manage(request.user, emp.user):
        raise PermissionDenied
    return _delete_person(request, emp)


# ── advances ─────────────────────────────────────────────────────────────────

@workshop_required
def advances(request):
    ws = request.workshop
    boxes = _boxes(ws)
    if request.method == 'POST':
        require(request.user, 'advances.add')
        emp = _people(ws).filter(pk=request.POST.get('employee') or 0).first()
        box = boxes.filter(pk=request.POST.get('cashbox') or 0).first()
        when = _date(request.POST.get('date'))
        try:
            if not (emp and box and when):
                raise PayrollError(_('اختر الموظف والخزينة واكتب تاريخاً صحيحاً.'))
            a = services.create_advance(ws, request.user, emp, request.POST.get('amount'), when, box, request.POST.get('note', ''))
            audit(request, 'advance_add', emp.name, a.amount)
            messages.success(request, _('سُجّلت السلفة.'))
            return redirect('payroll:advances')
        except PayrollError as exc:
            _fail(request, exc)
    qs = Advance.objects.filter(workshop=ws).select_related('employee', 'cashbox')
    return render(request, 'payroll/advances.html', {
        'items': qs, 'employees': _people(ws).filter(is_active=True), 'boxes': boxes,
        'pending': qs.filter(status='pending').aggregate(s=Sum('amount'))['s'] or ZERO, 'today': timezone.localdate()})


@workshop_required
@require_POST
def advance_cancel(request, pk):
    adv = get_object_or_404(Advance, pk=pk, workshop=request.workshop)
    try:
        services.cancel_advance(adv)
        audit(request, 'advance_cancel', adv.employee.name, adv.amount)
        messages.success(request, _('أُلغيت السلفة وسُجّل قيد عكسي.'))
    except PayrollError as exc:
        _fail(request, exc)
    return redirect('payroll:advances')


# ── bonuses and deductions ───────────────────────────────────────────────────

@workshop_required
def incentives(request):
    ws = request.workshop
    boxes = _boxes(ws)
    if request.method == 'POST':
        require(request.user, 'incentives.add')
        emp = _people(ws).filter(pk=request.POST.get('employee') or 0).first()
        when = _date(request.POST.get('date'))
        kind = request.POST.get('kind')
        try:
            if not (emp and when and kind in dict(Incentive.KINDS)):
                raise PayrollError(_('اختر الموظف والنوع واكتب تاريخاً صحيحاً.'))
            i = services.create_incentive(ws, request.user, emp, kind, request.POST.get('amount'), request.POST.get('description', ''),
                                          when, request.POST.get('payout', 'with_salary'),
                                          boxes.filter(pk=request.POST.get('cashbox') or 0).first())
            audit(request, 'incentive_add', f'{emp.name} · {i.get_kind_display()}', i.amount)
            messages.success(request, _('سُجّل الحافز / الخصم.'))
            return redirect('payroll:incentives')
        except PayrollError as exc:
            _fail(request, exc)
    return render(request, 'payroll/incentives.html', {
        'items': Incentive.objects.filter(workshop=ws).select_related('employee', 'cashbox'),
        'employees': _people(ws).filter(is_active=True), 'boxes': boxes, 'today': timezone.localdate()})


@workshop_required
@require_POST
def incentive_cancel(request, pk):
    inc = get_object_or_404(Incentive, pk=pk, workshop=request.workshop)
    try:
        services.cancel_incentive(inc)
        audit(request, 'incentive_cancel', f'{inc.employee.name} · {inc.get_kind_display()}', inc.amount)
        messages.success(request, _('أُلغي وسُجّل قيد عكسي.'))
    except PayrollError as exc:
        _fail(request, exc)
    return redirect('payroll:incentives')


# ── pay slips ────────────────────────────────────────────────────────────────

@workshop_required
def payslips(request):
    return render(request, 'payroll/payslips.html', {
        'items': Payslip.objects.filter(workshop=request.workshop).select_related('employee')})


@workshop_required
def payslip_new(request):
    ws = request.workshop
    boxes = _boxes(ws)
    emp = _people(ws).filter(pk=request.GET.get('employee') or request.POST.get('employee') or 0).first()
    today = timezone.localdate()
    start = _date(request.GET.get('from') or request.POST.get('from'), today.replace(day=1))
    end = _date(request.GET.get('to') or request.POST.get('to'), today)
    if request.method == 'POST' and emp:
        box = boxes.filter(pk=request.POST.get('cashbox') or 0).first()
        try:
            if not box:
                raise PayrollError(_('اختر الخزينة.'))
            slip = services.create_payslip(
                ws, request.user, emp, start, end, request.POST.get('base'), box,
                advance_ids=[int(x) for x in request.POST.getlist('advance') if x.isdigit()],
                incentive_ids=[int(x) for x in request.POST.getlist('incentive') if x.isdigit()],
                commission_pct=request.POST.get('commission') or None,
                units=services._money(request.POST['units']) if request.POST.get('units') else None,
                note=request.POST.get('note', ''))
            audit(request, 'payslip_add', f'#{slip.number} {emp.name}', slip.net)
            return redirect('payroll:payslip', pk=slip.pk)
        except PayrollError as exc:
            _fail(request, exc)
    ctx = {'employees': _people(ws).filter(is_active=True), 'emp': emp, 'boxes': boxes, 'start': start, 'end': end}
    if emp:
        total, orders = services.technician_earnings(emp, start, end)
        ctx.update({
            'advances': emp.advances.filter(status='pending', payslip__isnull=True),
            'incentives': emp.incentives.filter(status='pending', payslip__isnull=True, payout='with_salary'),
            'earnings': total, 'earning_orders': orders,
            'default_base': emp.rate if emp.pay_type == 'monthly' else ZERO})
    return render(request, 'payroll/payslip_new.html', ctx)


@workshop_required
def payslip_detail(request, pk):
    slip = get_object_or_404(Payslip.objects.select_related('employee', 'cashbox'), pk=pk, workshop=request.workshop)
    return render(request, 'payroll/payslip.html', {
        'slip': slip, 'advances': slip.advance_items.all(), 'incentives': slip.incentive_items.all()})


def _slip_action(request, pk, fn, done):
    slip = get_object_or_404(Payslip, pk=pk, workshop=request.workshop)
    try:
        fn(slip)
        audit(request, f'payslip_{fn.__name__.split("_")[0]}', f'#{slip.number} {slip.employee.name}', slip.net)
        messages.success(request, done)
    except PayrollError as exc:
        _fail(request, exc)
    return slip


@workshop_required
@require_POST
def payslip_pay(request, pk):
    _slip_action(request, pk, services.pay_payslip, _('تم صرف الراتب وسُجّل في الحسابات.'))
    return redirect('payroll:payslip', pk=pk)


@workshop_required
@require_POST
def payslip_cancel(request, pk):
    _slip_action(request, pk, services.cancel_payslip, _('أُلغي الكشف وسُجّل قيد عكسي، وعادت السلف والحوافز قائمة.'))
    return redirect('payroll:payslip', pk=pk)


@workshop_required
@require_POST
def payslip_delete(request, pk):
    slip = get_object_or_404(Payslip, pk=pk, workshop=request.workshop)
    try:
        services.delete_draft(slip)
        messages.success(request, _('حُذفت المسودة.'))
        return redirect('payroll:payslips')
    except PayrollError as exc:
        _fail(request, exc)
    return redirect('payroll:payslip', pk=pk)


# ── report ───────────────────────────────────────────────────────────────────

@workshop_required
def report(request):
    """Staff cost: the last six months against what was invoiced, and the chosen month employee by employee."""
    ws = request.workshop
    start, end = _month(request)
    months = []
    y, m = start.year, start.month
    for _i in range(6):
        a, b = date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1)
        by = dict(Entry.objects.filter(workshop=ws, kind__in=('salary', 'bonus', 'deduction'), date__gte=a, date__lt=b)
                  .values_list('kind').annotate(s=Sum('employee_amount')))
        revenue = Entry.objects.filter(workshop=ws, kind='invoice', date__gte=a, date__lt=b).aggregate(s=Sum('customer_amount'))['s'] or ZERO
        cost = sum(by.values(), ZERO)
        months.append({'month': a, 'salary': by.get('salary', ZERO), 'bonus': by.get('bonus', ZERO), 'deduction': -by.get('deduction', ZERO),
                       'cost': cost, 'revenue': revenue, 'pct': (cost * 100 / revenue).quantize(Decimal('0.1')) if revenue else None})
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    per = {}
    for r in (Entry.objects.filter(workshop=ws, employee__isnull=False, date__gte=start, date__lt=end)
              .values('employee', 'kind').annotate(s=Sum('employee_amount'))):
        per.setdefault(r['employee'], {})[r['kind']] = r['s']
    emps = {e.pk: e for e in Employee.objects.filter(workshop=ws)}
    rows = []
    for emp_id, k in per.items():
        rows.append({'e': emps.get(emp_id), 'salary': k.get('salary', ZERO), 'bonus': k.get('bonus', ZERO), 'deduction': -k.get('deduction', ZERO),
                     'cost': k.get('salary', ZERO) + k.get('bonus', ZERO) + k.get('deduction', ZERO),
                     'advance': -k.get('advance', ZERO), 'paid': -k.get('staff_payment', ZERO)})
    rows.sort(key=lambda r: -r['cost'])
    return render(request, 'payroll/report.html', {
        'month': start, 'months': months, 'rows': rows, 'total': sum((r['cost'] for r in rows), ZERO),
        'advances_total': Advance.objects.filter(workshop=ws, status='pending').aggregate(s=Sum('amount'))['s'] or ZERO})


# ── technicians ──────────────────────────────────────────────────────────────

@workshop_required
def technicians(request):
    """How each technician did in a month: cars delivered, the labour they billed, repair time against their own
    estimate, and the customers' ratings. Pure reporting; what they are paid lives with the pay slips."""
    ws = request.workshop
    start, end = _month(request)
    t0, t1 = day_range(start, end)
    orders = list(WorkOrder.objects.filter(Q(assignments__isnull=False) | Q(items__technician__isnull=False),
                                           workshop=ws, delivered_at__gte=t0, delivered_at__lt=t1)
                  .distinct().select_related('rating').prefetch_related('items', 'assignments'))
    per = {}
    for o in orders:   # a shared car counts for each of its technicians, each with their own labour
        shares = o.labor_shares()
        for uid in {a.user_id for a in o.assignments.all()} | set(shares):
            r = per.setdefault(uid, {'orders': 0, 'labor': ZERO, 'mins': [], 'est': 0, 'over': 0, 'stars': []})
            r['orders'] += 1
            r['labor'] += shares.get(uid, ZERO)
            if o.started_at:
                m = ((o.ready_at or o.delivered_at) - o.started_at).total_seconds() / 60
                r['mins'].append(m)
                if o.estimated_minutes:
                    r['est'] += 1
                    r['over'] += m > o.estimated_minutes
            if hasattr(o, 'rating'):
                r['stars'].append(o.rating.stars)
    files = dict(_people(ws).filter(user__isnull=False).values_list('user_id', 'pk'))
    rows = []
    for u in _accounts(ws).filter(role='technician'):
        r = per.get(u.pk, {'orders': 0, 'labor': ZERO, 'mins': [], 'est': 0, 'over': 0, 'stars': []})
        rows.append({'u': u, 'file': files.get(u.pk), 'orders': r['orders'], 'labor': r['labor'],
                     'avg': round(sum(r['mins']) / len(r['mins'])) if r['mins'] else None,
                     'over': r['over'], 'est': r['est'],
                     'stars': round(sum(r['stars']) / len(r['stars']), 1) if r['stars'] else None, 'rated': len(r['stars']),
                     'full': round(sum(r['stars']) / len(r['stars'])) if r['stars'] else 0,
                     'open': WorkOrder.objects.filter(workshop=ws, assignments__user=u).exclude(status__in=('delivered', 'cancelled')).count()})
    rows.sort(key=lambda r: (not r['u'].is_active, -r['labor']))
    rated = [r['stars'] for r in rows if r['stars'] is not None]
    totals = {'labor': sum((r['labor'] for r in rows), ZERO), 'orders': len(orders),   # a shared car is one car
              'open': WorkOrder.objects.filter(workshop=ws, assignments__isnull=False)
              .exclude(status__in=('delivered', 'cancelled')).distinct().count(), 'stars': round(sum(rated) / len(rated), 1) if rated else None}
    prev = date(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1)
    this = timezone.localdate().replace(day=1)
    return render(request, 'payroll/technicians.html', {
        'rows': rows, 'month': start, 'totals': totals, 'prev': prev, 'next': end if end <= this else None, 'is_this': start == this})
