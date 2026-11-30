"""QA driver: acts through real HTTP pages (like a user); reads the throw-away database only to verify."""
import os, re, sys, threading, http.cookiejar, urllib.request, urllib.parse
from decimal import Decimal as D
sys.path[:0] = ['/tmp/ba_qa', '/home/khattab/LocalServer/banan/projects/bananauto']
os.environ['DJANGO_SETTINGS_MODULE'] = 'db_settings'
import django; django.setup()
from django.db import connection
from apps.accounts.models import User
from apps.billing.models import Invoice, Payment
from apps.core.models import Workshop, Expense
from apps.customers.models import Customer, Vehicle, ServicePackage, PackagePurchase
from apps.finance.models import Cashbox, Entry, Voucher
from apps.finance.management.commands.audit_books import audit
from apps.inventory.models import Part, Supplier, PurchaseOrder, PurchaseLine, StockMovement
from apps.payroll.models import Employee, Advance, Incentive, Payslip
from apps.workorders.models import WorkOrder, WorkOrderItem
BASE = 'http://127.0.0.1:8765'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
class Web:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)
    def req(self, path, data=None, follow=True):
        url = BASE + path if path.startswith('/') else path
        body = None
        headers = {'Accept-Language': 'ar'}
        if data is not None:
            tok = next((c.value for c in self.jar if c.name == 'csrftoken'), None)
            if not tok: self.req('/login/'); tok = next(c.value for c in self.jar if c.name == 'csrftoken')
            body = urllib.parse.urlencode(dict(data, csrfmiddlewaretoken=tok), doseq=True).encode()
            headers['Referer'] = BASE + '/'
        try: r = self.op.open(urllib.request.Request(url, body, headers), timeout=60)
        except urllib.error.HTTPError as e: r = e
        code, html, loc = r.getcode(), r.read().decode('utf-8', 'replace'), r.headers.get('Location')
        self.last_location = loc
        if follow and code in (301, 302) and loc and loc.startswith('/'):
            c2, h2 = self.req(loc); return (c2 if c2 != 200 else 200), h2
        return code, html
    def get(self, p): return self.req(p)
    def post(self, p, d=None): return self.req(p, d or {})
    def login(self, u, pw):
        self.get('/login/'); c, h = self.post('/login/', {'username': u, 'password': pw}); return self
def msgs(html):
    return [re.sub(r'<[^>]+>', '', m).strip() for m in re.findall(r'<div class="msg [^"]*">(.*?)</div>', html, re.S)]
def fresh():
    connection.close()
def books(ws):
    fresh(); p, w = audit(ws); return p, w
def cash(ws):
    fresh()
    from django.db.models import Sum
    return {str(b.kind): (Entry.objects.filter(cashbox=b).aggregate(s=Sum('cash'))['s'] or D(0)) for b in Cashbox.objects.filter(workshop=ws).order_by('id')}
def parallel(fns):
    out = [None]*len(fns); gate = threading.Barrier(len(fns))
    def run(i):
        gate.wait(); out[i] = fns[i]()
    ts = [threading.Thread(target=run, args=(i,)) for i in range(len(fns))]
    [t.start() for t in ts]; [t.join() for t in ts]; return out
def approve(w, o):
    for s_ in ('quoted','approved'): w.post(f'/orders/{o.pk}/status/', {'status':s_})
