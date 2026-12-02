"""1.11 load: N concurrent signed-in users cycle the main pages for T seconds against gunicorn (production worker setup)."""
import random, statistics, sys, threading, time
import qa; qa.BASE = 'http://127.0.0.1:8770'
from qa import *
N, T = int(sys.argv[1]), int(sys.argv[2])
ws = Workshop.objects.get(name='ورشة المراجعة'); o = WorkOrder.objects.filter(workshop=ws).order_by('-pk').first()
pages = ['/', '/orders/', f'/orders/{o.pk}/', '/customers/', '/invoices/', '/inventory/', '/finance/', '/reports/']
sessions = [Web().login('boss', 'Strong-pass-77') for _ in range(N)]
times, errors, stop = [], [], time.time() + T
def user(w, seed):
    r = random.Random(seed)
    while time.time() < stop:
        p = r.choice(pages); t = time.time()
        try:
            c = w.req(p, follow=False)[0]
            if c >= 400: errors.append((p, c))
        except Exception as e:
            errors.append((p, str(e)[:40]))
        times.append(time.time() - t)
ts = [threading.Thread(target=user, args=(w, i)) for i, w in enumerate(sessions)]
[t.start() for t in ts]; [t.join() for t in ts]
q = sorted(times)
print(f'{N} users {T}s: {len(q)} requests ({len(q)/T:.1f}/s) · p50 {statistics.median(q)*1000:.0f}ms · p95 {q[int(len(q)*.95)]*1000:.0f}ms · '
      f'max {q[-1]*1000:.0f}ms · errors {len(errors)} {errors[:3]}')
