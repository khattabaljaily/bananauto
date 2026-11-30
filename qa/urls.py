import json
from qa import *
from django.urls import reverse
from apps.console.models import Ticket
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
o = WorkOrder.objects.filter(workshop=ws, invoice__isnull=False, inspections__isnull=True).order_by('pk')[0]
inv = Invoice.objects.filter(workshop=ws).order_by('pk')[0]; part = Part.objects.get(workshop=ws, name='فلتر زيت'); po = PurchaseOrder.objects.filter(workshop=ws).order_by('pk')[0]
cu = Customer.objects.filter(workshop=ws)[0]; v = Vehicle.objects.filter(workshop=ws)[0]; sup = Supplier.objects.filter(workshop=ws)[0]; emp = Employee.objects.filter(workshop=ws, deleted_at__isnull=True).exclude(user__role='technician')[0]
slip = Payslip.objects.filter(workshop=ws).order_by('pk')[0]; tech = User.objects.get(username='tech')
boss = Web().login('boss','Strong-pass-77')
boss.post(f'/orders/{o.pk}/inspect/in/', {'p_battery':'warn','p_brake_pads':'bad','fuel':'50','public':'1'})
boss.post('/orders/new/', {'vehicle': v.pk, 'complaint':'صوت عالي من المحرك عند التشغيل صباحاً', 'technician': tech.pk}); fresh(); o2 = WorkOrder.objects.filter(workshop=ws).order_by('-pk')[0]
boss.post(f'/orders/{o2.pk}/items/add/', {'kind':'labor','description':'فحص وإصلاح المحرك مع تغيير السيور والفلاتر الأساسية','quantity':'1','unit_price':'450','part':''})
boss.post(f'/orders/{o2.pk}/status/', {'status':'quoted'}); fresh(); o2.refresh_from_db()
def R(n, *a): return reverse(n, args=a)
pages = {
 'boss': [(n, R(n)) for n in ('dashboard','orders:list','orders:bays','orders:obd','orders:quick','orders:create','orders:claims','roadside:list','roadside:valet_list','customers:list','customers:create','customers:bookings','customers:reminders','customers:packages','notifications','invoices:list','finance:home','finance:entries','finance:cashboxes','expenses','payroll:advances','payroll:incentives','payroll:payslips','payroll:payslip_new','payroll:report','reports:overview','inventory:list','inventory:create','inventory:move','inventory:movements','inventory:count','inventory:report','inventory:po_list','inventory:suppliers','payroll:home','payroll:technicians','payroll:employee_new','payroll:technician_new','workshop_settings','public_settings','activity','subscription','support')]
   + [('order', R('orders:detail',o.pk)), ('order_quoted', R('orders:detail',o2.pk)), ('inspect', R('orders:inspect',o.pk,'in')), ('sign', R('orders:sign',o.pk,'in')), ('invoice', R('invoices:detail',inv.pk)), ('invoice_print', R('invoices:print',inv.pk)), ('invoice_edit', R('invoices:edit',inv.pk)), ('customer', R('customers:detail',cu.pk)), ('vehicle', R('customers:vehicle_detail',v.pk)), ('sticker', R('customers:sticker',v.pk)), ('part_history', R('inventory:history',part.pk)), ('po', R('inventory:po_detail',po.pk)), ('st_customer', R('finance:customer',cu.pk)), ('st_supplier', R('finance:supplier',sup.pk)), ('slip', R('payroll:payslip',slip.pk)), ('emp_edit', R('payroll:employee_edit',emp.pk))],
 'desk2': [('desk_dashboard', R('dashboard')), ('desk_order', R('orders:detail',o2.pk))],
 'tech': [('tech_dashboard', R('dashboard')), ('tech_mine', R('orders:mine')), ('tech_orders', R('orders:list')), ('tech_order', R('orders:detail',o2.pk)), ('tech_bays', R('orders:bays')), ('tech_obd', R('orders:obd'))],
 'anon': [('pub_login','/login/'), ('pub_register','/register/'), ('pub_track', f'/t/{o2.token}/'), ('pub_passport', f'/v/{v.token}/'), ('pub_sos', f'/v/{v.token}/sos/'), ('pub_valet', f'/v/{v.token}/valet/'), ('pub_verify', f'/i/{inv.token}/'), ('pub_quote','/quote/'), ('pub_reset','/password/reset/'), ('pub_404','/nothing-here/')],
}
sessions = {}
for u in ('boss','desk2','tech'):
    w = Web().login(u,'Strong-pass-77'); sessions[u] = next(c.value for c in w.jar if c.name == 'bananauto_session')
json.dump({'pages': pages, 'sessions': sessions}, open('/tmp/ba_qa/crawl.json','w')); print(sum(len(x) for x in pages.values()), 'pages')
