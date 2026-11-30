"""Reconcile the books against the documents and report anything that does not add up.

    python manage.py audit_books              # every workshop; exit status 1 when something is wrong
    python manage.py audit_books --workshop 1

Read-only: the ledger check runs inside a transaction that is always rolled back. Checks:
  ledger     every money document is mirrored by exactly the entries it should have (what ``ledger_sync`` would fix)
  customers  a customer's ledger balance = his live invoices minus everything he paid
  stock      each part's quantity = the sum of its movements; no negative average cost
  staff      an employee's balance = pending bonuses - pending deductions - pending advances
  sanity     invoices paid beyond their total
Warnings (printed, but they do not fail the run): delivered orders whose stock parts never left the shelf.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum

from apps.billing.models import Invoice, Payment
from apps.core.models import Workshop
from apps.customers.models import Customer
from apps.finance.models import Entry
from apps.finance.services import sync_workshop
from apps.inventory.models import Part
from apps.payroll.models import Advance, Employee, Incentive
from apps.workorders.models import WorkOrder

ZERO = Decimal('0')


class Rollback(Exception):
    pass


def audit(ws):
    """Return (problems, warnings) for one workshop; no problems = the books agree."""
    problems, warnings = [], []

    # ledger vs documents: run the sync for real inside a transaction we throw away
    try:
        with transaction.atomic():
            n = sync_workshop(ws.pk)
            if n:
                problems.append(f'ledger: {n} document(s) differ from their ledger entries (ledger_sync would post corrections)')
            raise Rollback
    except Rollback:
        pass

    # customers
    live = {}
    for inv in Invoice.objects.filter(workshop=ws).select_related('order', 'order__customer').prefetch_related('order__items', 'payments'):
        c = inv.order.customer_id
        paid = sum((p.amount for p in inv.payments.all()), ZERO)
        live[c] = live.get(c, ZERO) - paid + (ZERO if inv.order.status == 'cancelled' else inv.total)
        if paid > inv.total and inv.order.status != 'cancelled':
            problems.append(f'sanity: invoice #{inv.number} is paid {paid} but its total is {inv.total}')
    ledger = dict(Entry.objects.filter(workshop=ws, customer__isnull=False).values_list('customer').annotate(s=Sum('customer_amount')))
    for c in set(live) | set(ledger):
        a, b = live.get(c, ZERO), ledger.get(c, ZERO)
        if a != b:
            name = Customer.objects.filter(pk=c).values_list('name', flat=True).first()
            problems.append(f'customers: {name} (#{c}) invoices-minus-payments {a} but ledger {b}')

    # stock
    for p in Part.objects.filter(workshop=ws):
        moved = p.movements.aggregate(s=Sum('delta'))['s'] or ZERO
        if moved != p.quantity:
            problems.append(f'stock: {p.name} has {p.quantity} on hand but its movements add up to {moved}')
        if p.cost < 0:
            problems.append(f'stock: {p.name} has a negative average cost {p.cost}')
    for o in WorkOrder.objects.filter(workshop=ws, status='delivered', stock_deducted=False, items__part__isnull=False,
                                      items__approval='approved').distinct():
        warnings.append(f'delivered order #{o.number} has stock parts that never left the shelf (created already delivered?)')

    # orders: what left the shelf for a job = the approved stock lines of a delivered job, nothing for any other
    from apps.inventory.models import StockMovement, order_parts
    for o in WorkOrder.objects.filter(workshop=ws).prefetch_related('items'):
        moved = dict(StockMovement.objects.filter(order=o).values_list('part').annotate(s=Sum('delta')))
        want = {pid: -q for pid, q in order_parts(o).items()} if o.stock_deducted else {}
        for pid in set(moved) | set(want):
            if (moved.get(pid) or ZERO) != want.get(pid, ZERO):
                name = Part.objects.filter(pk=pid).values_list('name', flat=True).first()
                problems.append(f'order stock: order #{o.number}, {name}: movements {moved.get(pid) or ZERO} but the order implies {want.get(pid, ZERO)}')
    for p in Part.objects.filter(workshop=ws, quantity__lt=0):
        problems.append(f'stock: {p.name} is below zero ({p.quantity})')

    # staff
    bal = dict(Entry.objects.filter(workshop=ws, employee__isnull=False).values_list('employee').annotate(s=Sum('employee_amount')))
    for e in Employee.objects.filter(workshop=ws):
        want = ((Incentive.objects.filter(employee=e, status='pending', kind='bonus').aggregate(s=Sum('amount'))['s'] or ZERO)
                - (Incentive.objects.filter(employee=e, status='pending', kind='deduction').aggregate(s=Sum('amount'))['s'] or ZERO)
                - (Advance.objects.filter(employee=e, status='pending').aggregate(s=Sum('amount'))['s'] or ZERO))
        if bal.get(e.pk, ZERO) != want:
            problems.append(f'staff: {e.name} ledger balance {bal.get(e.pk, ZERO)} but pending items give {want}')
    return problems, warnings


class Command(BaseCommand):
    help = 'Reconcile ledger, stock and staff accounts against the documents (read-only).'

    def add_arguments(self, parser):
        parser.add_argument('--workshop', type=int, help='only this workshop id')

    def handle(self, *args, **opts):
        qs = Workshop.objects.all()
        if opts['workshop']:
            qs = qs.filter(pk=opts['workshop'])
        bad = 0
        for ws in qs:
            found, warned = audit(ws)
            bad += len(found)
            self.stdout.write(f'{ws.pk} {ws.name}: ' + ('OK' if not found else f'{len(found)} problem(s)')
                              + (f', {len(warned)} warning(s)' if warned else ''))
            for line in found:
                self.stdout.write(f'   - {line}')
            for line in warned:
                self.stdout.write(f'   ! {line}')
        if bad:
            raise CommandError(f'{bad} problem(s) found')
