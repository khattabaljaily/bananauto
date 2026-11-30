import json, sys, os
from PIL import Image, ImageDraw
res = json.load(open('/tmp/ba_qa/crawl-results.json'))
names = [r['name'].replace(':','_') for r in res if r['mode']=='mob']
os.makedirs('/tmp/ba_qa/sheets', exist_ok=True)
per, W, H = 6, 390, 1500
for k in range(0, len(names), per):
    sheet = Image.new('RGB', ((W+16)*per, H+34), (255,255,255)); d = ImageDraw.Draw(sheet)
    for j, n in enumerate(names[k:k+per]):
        im = Image.open(f'/tmp/ba_qa/shots/mob-{n}.png').crop((0,0,W,H)); sheet.paste(im, (j*(W+16), 34)); d.text((j*(W+16)+8, 10), n, fill=(200,0,0))
    sheet.save(f'/tmp/ba_qa/sheets/m{k//per:02d}.png')
print(len(names), (len(names)+per-1)//per)
