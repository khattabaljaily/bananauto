from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.billing.models import Invoice, Payment
from apps.core.decorators import OWNER, workshop_required
from apps.workorders import ai
from apps.workorders.models import WorkOrderItem


def _month(request):
    try:
        y, m = map(int, request.GET.get('month', '').split('-'))
        return date(y, m, 1)
    except ValueError:
        t = timezone.localdate()
        return date(t.year, t.month, 1)


@workshop_required(roles=OWNER)
def overview(request):
    ws = request.workshop
    start = _month(request)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    invoices = (Invoice.objects.filter(workshop=ws, issued_at__date__gte=start, issued_at__date__lt=end)
                .select_related('order__technician', 'order__vehicle').prefetch_related('order__items'))

    revenue = cost = Decimal('0')
    by_tech = defaultdict(lambda: {'orders': 0, 'revenue': Decimal('0'), 'profit': Decimal('0')})
    rows = []
    for inv in invoices:
        c = sum((i.quantity * i.unit_cost for i in inv.order.items.all()), Decimal('0'))
        profit = inv.total - c
        revenue += inv.total
        cost += c
        t = inv.order.technician.display_name() if inv.order.technician else 'بدون فني'
        by_tech[t]['orders'] += 1
        by_tech[t]['revenue'] += inv.total
        by_tech[t]['profit'] += profit
        rows.append((inv, c, profit))

    collected = Payment.objects.filter(invoice__workshop=ws, paid_at__date__gte=start,
                                       paid_at__date__lt=end).aggregate(s=Sum('amount'))['s'] or 0
    top_parts = (WorkOrderItem.objects.filter(order__workshop=ws, kind='part',
                                              order__invoice__issued_at__date__gte=start,
                                              order__invoice__issued_at__date__lt=end)
                 .values('description').annotate(n=Sum('quantity')).order_by('-n')[:5])
    return render(request, 'reports/overview.html', {
        'month': start, 'revenue': revenue, 'cost': cost, 'profit': revenue - cost, 'collected': collected,
        'by_tech': sorted(by_tech.items(), key=lambda kv: -kv[1]['profit']), 'rows': rows,
        'top_parts': top_parts, 'ai_used': ai.used_this_month(ws), 'ai_limit': ws.ai_monthly_limit})
