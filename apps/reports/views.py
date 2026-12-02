from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Avg, Count, Min, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.billing.models import Invoice, Payment
from apps.core.dates import day_range
from apps.core.decorators import workshop_required
from apps.workorders import ai
from apps.core.models import Expense
from apps.customers.models import PackagePurchase
from apps.workorders.models import ServiceRating, WorkOrder, WorkOrderItem
from apps.workorders.zones import ZONE_LABELS
from django.utils.translation import gettext as _


def _month(request):
    try:
        y, m = map(int, request.GET.get('month', '').split('-'))
        return date(y, m, 1)
    except ValueError:
        t = timezone.localdate()
        return date(t.year, t.month, 1)


@workshop_required
def overview(request):
    ws = request.workshop
    start = _month(request)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    t0, t1 = day_range(start, end)
    # a cancelled job is not revenue (its invoice is reversed in the accounts), whichever month it was invoiced in
    invoices = (Invoice.objects.filter(workshop=ws, issued_at__gte=t0, issued_at__lt=t1).exclude(order__status='cancelled')
                .select_related('order__vehicle__plate_style', 'order__customer')
                .prefetch_related('order__items', 'order__assignments__user'))

    revenue = cost = Decimal('0')
    kinds = {'labor': {'revenue': Decimal('0'), 'cost': Decimal('0')}, 'part': {'revenue': Decimal('0'), 'cost': Decimal('0')}}
    by_tech = defaultdict(lambda: {'orders': 0, 'revenue': Decimal('0'), 'profit': Decimal('0')})
    rows = []
    for inv in invoices:
        c = sum((i.quantity * i.unit_cost for i in inv.order.items.all() if i.approval == 'approved'), Decimal('0'))
        for i in inv.order.items.all():
            if i.approval == 'approved' and i.kind in kinds:
                kinds[i.kind]['revenue'] += i.total
                kinds[i.kind]['cost'] += i.quantity * i.unit_cost
        profit = inv.total - c
        revenue += inv.total
        cost += c
        t = inv.order.technician_names or _('بدون فني')
        by_tech[t]['orders'] += 1
        by_tech[t]['revenue'] += inv.total
        by_tech[t]['profit'] += profit
        rows.append((inv, c, profit))

    collected = Payment.objects.filter(invoice__workshop=ws, paid_at__gte=t0,
                                       paid_at__lt=t1).aggregate(s=Sum('amount'))['s'] or 0
    top_parts = (WorkOrderItem.objects.filter(order__workshop=ws, kind='part', approval='approved',
                                              order__invoice__issued_at__gte=t0,
                                              order__invoice__issued_at__lt=t1).exclude(order__status='cancelled')
                 .values('description').annotate(n=Sum('quantity')).order_by('-n')[:5])
    # repair time: from "in progress" to "ready" (or delivery), against what the technician estimated
    done = list(WorkOrder.objects.filter(workshop=ws, delivered_at__gte=t0, delivered_at__lt=t1, started_at__isnull=False))
    mins = [((o.ready_at or o.delivered_at) - o.started_at).total_seconds() / 60 for o in done]
    est = [(o.estimated_minutes, m) for o, m in zip(done, mins) if o.estimated_minutes]
    timing = {'n': len(done), 'avg': round(sum(mins) / len(mins)) if mins else None,
              'avg_est': round(sum(e for e, _m in est) / len(est)) if est else None,
              'over': sum(1 for e, m in est if m > e), 'with_est': len(est)}
    # most frequent fault areas per make
    by_make = defaultdict(Counter)
    makes = Counter()
    for o in WorkOrder.objects.filter(workshop=ws, created_at__gte=t0, created_at__lt=t1).select_related('vehicle'):
        make = (o.vehicle.make or '').strip() or _('غير محددة')
        makes[make] += 1
        by_make[make].update(z for z in o.zones if z in ZONE_LABELS)
    faults = [{'make': m, 'n': n, 'zones': [(ZONE_LABELS[z], c) for z, c in by_make[m].most_common(3)]} for m, n in makes.most_common(6)]
    ratings = ServiceRating.objects.filter(workshop=ws, created_at__gte=t0, created_at__lt=t1)
    r_stats = ratings.aggregate(a=Avg('stars'), n=Count('id'))
    # money comes from the ledger, the same entries the accounts screens show: a month that has been read never changes,
    # and a correction made today (a deleted expense, a cancelled job) lands in today's month on both screens
    from apps.finance.models import Entry
    booked = Entry.objects.filter(workshop=ws, date__gte=start, date__lt=end)

    def total_of(kinds_, field):
        return booked.filter(kind__in=kinds_).aggregate(s=Sum(field))['s'] or Decimal('0')
    from apps.finance.services import prior_expense_corrections
    corrections = prior_expense_corrections(ws, start, end).aggregate(s=Sum('cash'))['s'] or Decimal('0')
    expenses = -(total_of(('expense',), 'cash') - corrections)       # this month's own expenses; a deleted expense of an
                                                                      # earlier month is on its own line, not a negative expense
    revenue = total_of(('invoice',), 'customer_amount')
    packages_sold = total_of(('package',), 'cash')
    # cost of what was billed: the lines of this month's invoices, less those of jobs cancelled this month
    cost = Decimal('0')
    moved = booked.filter(kind='invoice', invoice__isnull=False).values_list('invoice').annotate(s=Sum('customer_amount'))
    sign = {}
    history = (Entry.objects.filter(invoice_id__in=[inv_id for inv_id, _amount in moved], kind='invoice').order_by().values('invoice_id')
               .annotate(first=Min('date'), live=Sum('customer_amount', filter=Q(date__lt=end)),
                         before=Sum('customer_amount', filter=Q(date__lt=start))))
    for h in history:
        sign[h['invoice_id']] = (1 if h['live'] else 0) - (1 if h['before'] and h['first'] < start else 0)
    for inv in Invoice.objects.filter(pk__in=[k for k, v in sign.items() if v]).prefetch_related('order__items'):
        cost += sign[inv.pk] * sum((i.quantity * i.unit_cost for i in inv.order.items.all() if i.approval == 'approved'), Decimal('0'))
    # stock that disappeared: damaged / lost, and stock-count differences (a surplus counts back); reversals net out
    from apps.inventory.models import StockMovement
    losses = -sum((m.delta * (m.unit_cost or 0) for m in StockMovement.objects.filter(
        part__workshop=ws, reason__in=('damage', 'count'), created_at__gte=t0, created_at__lt=t1)), Decimal('0'))
    # pay slips, bonuses and deductions booked in the ledger (see apps.payroll); the free-text 'salaries' expense stays an expense
    payroll = Entry.objects.filter(workshop=ws, kind__in=('salary', 'bonus', 'deduction'), date__gte=start, date__lt=end).aggregate(s=Sum('employee_amount'))['s'] or Decimal('0')
    return render(request, 'reports/overview.html', {
        'kinds': [(k, v['revenue'], v['cost'], v['revenue'] - v['cost']) for k, v in kinds.items()], 'timing': timing, 'faults': faults,
        'rating_avg': round(r_stats['a'], 1) if r_stats['a'] else None, 'rating_n': r_stats['n'], 'recent_ratings': ratings.select_related('order__customer')[:5],
        'expenses': expenses, 'payroll': payroll, 'packages_sold': packages_sold, 'losses': losses, 'corrections': corrections, 'net': revenue - cost + packages_sold - expenses + corrections - payroll - losses,
        'month': start, 'revenue': revenue, 'cost': cost, 'profit': revenue - cost, 'collected': collected,
        'by_tech': sorted(by_tech.items(), key=lambda kv: -kv[1]['profit']), 'rows': rows,
        'top_parts': top_parts, 'ai_used': ai.used_this_month(ws), 'ai_limit': ws.ai_monthly_limit})
