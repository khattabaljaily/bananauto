import json
from qa import *
from django.urls import reverse
from apps.console.models import Ticket, SubscriptionPayment
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
root = Web().login('root','Strong-pass-77'); root.post('/platform/backups/create/')
t = Ticket.objects.filter(workshop=ws).first() or Ticket.objects.create(workshop=ws, subject='سؤال')
pages = [(n, reverse('platform:'+n)) for n in ('home','workshops','workshop_new','payments','payment_new','reports','ai','tickets','quotes','broadcasts','staff','settings','log','backups','plates','plate_new')]
pages += [('workshop', reverse('platform:workshop', args=[ws.pk])), ('ticket', reverse('platform:ticket', args=[t.pk])), ('receipt', reverse('platform:receipt', args=[SubscriptionPayment.objects.first().pk]))]
json.dump({'pages':{'root':[('p_'+n,u) for n,u in pages]}, 'sessions':{'root': next(c.value for c in root.jar if c.name=='bananauto_session')}}, open('/tmp/ba_qa/crawl.json','w'))
