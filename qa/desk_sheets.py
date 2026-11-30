import json, os
from PIL import Image, ImageDraw
res = json.load(open('/tmp/ba_qa/crawl-results.json'))
names = [r['name'].replace(':','_') for r in res if r['mode']=='desk']
os.makedirs('/tmp/ba_qa/sheets', exist_ok=True)
for k in range(0, len(names), 4):
    sheet = Image.new('RGB', (683*2+12, 425*2+60), (255,255,255)); d = ImageDraw.Draw(sheet)
    for j, n in enumerate(names[k:k+4]):
        im = Image.open(f'/tmp/ba_qa/shots/desk-{n}.png').crop((0,0,1366,850)).resize((683,425), Image.LANCZOS)
        x, y = (j%2)*695, (j//2)*455; sheet.paste(im, (x, y+28)); d.text((x+8, y+8), n, fill=(200,0,0))
    sheet.save(f'/tmp/ba_qa/sheets/d{k//4:02d}.png')
print((len(names)+3)//4, names)
