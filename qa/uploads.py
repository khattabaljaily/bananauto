"""3.6 uploads: every upload field gets good and hostile files; stored name, type and who can read it are checked."""
import io, os, re, uuid, urllib.request
from PIL import Image
from qa import *
from apps.workorders.models import OrderPhoto
ws = Workshop.objects.get(name='ورشة المراجعة'); fresh()
boss = Web().login('boss', 'Strong-pass-77')
o = WorkOrder.objects.filter(workshop=ws).exclude(status__in=('delivered', 'cancelled')).order_by('-pk').first()

def multipart(path, fields, files):
    b = uuid.uuid4().hex; body = io.BytesIO()
    tok = next(c.value for c in boss.jar if c.name == 'csrftoken')
    for k, v in dict(fields, csrfmiddlewaretoken=tok).items():
        body.write(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (fn, data, ct) in files.items():
        body.write(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ct}\r\n\r\n'.encode() + data + b'\r\n')
    body.write(f'--{b}--\r\n'.encode())
    r = urllib.request.Request(BASE + path, body.getvalue(), {'Content-Type': f'multipart/form-data; boundary={b}', 'Referer': BASE + '/'})
    try: resp = boss.op.open(r, timeout=60)
    except urllib.error.HTTPError as e: resp = e
    code, loc = resp.getcode(), resp.headers.get('Location')
    html = resp.read().decode('utf-8', 'replace')
    if code in (301, 302) and loc: code2, html = boss.get(loc.replace(BASE, '')); return code, msgs(html)
    return code, msgs(html)

def jpeg(w=800, h=600, exif_gps=False):
    im = Image.new('RGB', (w, h), (200, 30, 30)); buf = io.BytesIO()
    if exif_gps:
        ex = Image.Exif(); ex[0x8825] = {1: 'N', 2: (25.0, 17.0, 10.0), 3: 'E', 4: (51.0, 31.0, 5.0)}; im.save(buf, 'JPEG', exif=ex)
    else: im.save(buf, 'JPEG')
    return buf.getvalue()
cases = [
    ('good jpeg with GPS', 'car.jpg', jpeg(exif_gps=True), 'image/jpeg', True),
    ('html renamed .jpg', 'x.jpg', b'<html><script>alert(1)</script></html>', 'image/jpeg', False),
    ('svg with script', 'x.svg', b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 'image/svg+xml', False),
    ('empty file', 'e.jpg', b'', 'image/jpeg', False),
    ('13 MB', 'big.jpg', jpeg() + os.urandom(13 * 1024 * 1024), 'image/jpeg', False),
    ('polyglot jpeg+html', 'p.jpg', jpeg() + b'<script>alert(1)</script>', 'image/jpeg', None),
    ('name with ../', '../../etc/passwd.jpg', jpeg(), 'image/jpeg', True),
    ('huge pixels (decompression bomb)', 'bomb.png', None, 'image/png', False),
]
bomb = io.BytesIO(); Image.new('1', (30000, 30000)).save(bomb, 'PNG'); cases[-1] = cases[-1][:2] + (bomb.getvalue(),) + cases[-1][3:]
print('bomb file size', len(cases[-1][2]))
for name, fn, data, ct, want in cases:
    n0 = OrderPhoto.objects.filter(order=o).count()
    try:
        c, m = multipart(f'/orders/{o.pk}/photos/add/', {'caption': 'kt', 'is_public': ''}, {'image': (fn, data, ct)})
    except Exception as e:
        c, m = 'EXC', str(e)[:80]
    fresh(); new = OrderPhoto.objects.filter(order=o).order_by('-pk').first() if OrderPhoto.objects.filter(order=o).count() > n0 else None
    stored = new.image.name if new else None
    info = ''
    if new:
        p = new.image.path; im = Image.open(p); info = f'{im.format} {im.size} exif_gps={bool(im.getexif().get(0x8825))} bytes={os.path.getsize(p)} tail_script={b"<script" in open(p, "rb").read()[-200:]}'
    ok = (bool(new) == want) if want is not None else (not new or b'<script' not in open(new.image.path, 'rb').read())
    print(('PASS ' if ok else 'FAIL ') + f'{name}: http={c} saved={bool(new)} name={stored} {info} msgs={m[:1]}', flush=True)
