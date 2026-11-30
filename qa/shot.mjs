import {spawn} from 'node:child_process';
import {writeFileSync, mkdtempSync, readFileSync} from 'node:fs';
const cfg = JSON.parse(readFileSync('/tmp/ba_qa/crawl.json')), base='http://127.0.0.1:8765', jobs = JSON.parse(process.argv[2]);
const chrome = spawn('google-chrome', ['--headless=new','--disable-gpu','--remote-debugging-port=0','--user-data-dir='+mkdtempSync('/tmp/ba_qa/p-'),'about:blank']);
const wsUrl = await new Promise(ok => chrome.stderr.on('data', d => { const m = String(d).match(/ws:\/\/\S+/); if (m) ok(m[0]); }));
const t = (await (await fetch(`http://127.0.0.1:${new URL(wsUrl).port}/json`)).json()).find(t=>t.type==='page');
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
let id=0; const w=new Map(); ws.onmessage=m=>{const d=JSON.parse(m.data); if(d.id) w.get(d.id)?.(d)};
const send=(method,params={})=>new Promise(r=>{w.set(++id,r);ws.send(JSON.stringify({id,method,params}))}); const sleep=ms=>new Promise(r=>setTimeout(r,ms));
await send('Page.enable'); await send('Network.enable'); await send('Network.setCacheDisabled',{cacheDisabled:true});
for (const [who,url,width,height,name] of jobs) {
  await send('Network.clearBrowserCookies'); await send('Network.setCookie',{name:'bananauto_session',value:cfg.sessions[who],url:base});
  await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<500}); await send('Page.navigate',{url:base+url}); await sleep(1800);
  writeFileSync(`/tmp/ba_qa/shots/${name}.png`, Buffer.from((await send('Page.captureScreenshot')).result.data,'base64'));
}
chrome.kill(); process.exit(0);
