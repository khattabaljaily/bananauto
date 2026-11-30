import {spawn} from 'node:child_process';
import {writeFileSync, mkdtempSync, readFileSync} from 'node:fs';
const c = JSON.parse(readFileSync('/tmp/ba_qa/theme.json')), cfg = JSON.parse(readFileSync('/tmp/ba_qa/crawl.json')), base='http://127.0.0.1:8765';
const pick = ['finance:cashboxes','orders:list','order_quoted','po','st_supplier','payroll:report','activity','orders:obd'];
const urls = cfg.pages.boss.filter(p=>pick.includes(p[0]));
const chrome = spawn('google-chrome', ['--headless=new','--disable-gpu','--remote-debugging-port=0','--force-prefers-reduced-motion','--user-data-dir='+mkdtempSync('/tmp/ba_qa/p-'),'about:blank']);
const wsUrl = await new Promise(ok => chrome.stderr.on('data', d => { const m = String(d).match(/ws:\/\/\S+/); if (m) ok(m[0]); }));
const t = (await (await fetch(`http://127.0.0.1:${new URL(wsUrl).port}/json`)).json()).find(t=>t.type==='page');
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
let id=0; const w=new Map(); ws.onmessage=m=>{const d=JSON.parse(m.data); if(d.id) w.get(d.id)?.(d)};
const send=(method,params={})=>new Promise(r=>{w.set(++id,r);ws.send(JSON.stringify({id,method,params}))}); const sleep=ms=>new Promise(r=>setTimeout(r,ms)); const js=async x=>(await send('Runtime.evaluate',{expression:x,returnByValue:true})).result?.result?.value;
await send('Page.enable'); await send('Network.enable'); await send('Network.setCookie',{name:'bananauto_session',value:c.session,url:base});
await send('Page.navigate',{url:base+'/'}); await sleep(1500);
for (const mode of ['day','en']) {
  if (mode==='day') await js(`localStorage.setItem('baTheme','day')`); else { await js(`localStorage.setItem('baTheme','night')`); await send('Network.setCookie',{name:'bananauto_lang',value:'en',url:base}); }
  for (const [name,url] of urls) for (const [dev,wd,h] of [['desk',1366,850],['mob',390,844]]) {
    await send('Emulation.setDeviceMetricsOverride',{width:wd,height:h,deviceScaleFactor:1,mobile:dev==='mob'}); await send('Page.navigate',{url:base+url}); await sleep(1700);
    writeFileSync(`/tmp/ba_qa/shots/${mode}-${dev}-${name.replace(':','_')}.png`, Buffer.from((await send('Page.captureScreenshot')).result.data,'base64'));
  }
}
chrome.kill(); process.exit(0);
