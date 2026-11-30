import {spawn} from 'node:child_process';
import {writeFileSync, mkdtempSync, readFileSync} from 'node:fs';
const cfg = JSON.parse(readFileSync('/tmp/ba_qa/crawl.json')), base = 'http://127.0.0.1:8765';
const chrome = spawn('google-chrome', ['--headless=new','--disable-gpu','--remote-debugging-port=0','--force-prefers-reduced-motion','--user-data-dir='+mkdtempSync('/tmp/ba_qa/p-'),'about:blank']);
const wsUrl = await new Promise(ok => chrome.stderr.on('data', d => { const m = String(d).match(/ws:\/\/\S+/); if (m) ok(m[0]); }));
const target = (await (await fetch(`http://127.0.0.1:${new URL(wsUrl).port}/json`)).json()).find(t => t.type === 'page');
const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const waiting = new Map(); let errs = [], status = 0, current = '';
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id) waiting.get(d.id)?.(d);
  if (d.method === 'Runtime.exceptionThrown') errs.push('JS ' + (d.params.exceptionDetails.exception?.description || '').split('\n')[0]);
  if (d.method === 'Network.responseReceived') { const r = d.params.response; if (d.params.type === 'Document') status = r.status; else if (r.status >= 400) errs.push(r.status + ' ' + r.url.replace(base,'')); }
  if (d.method === 'Page.javascriptDialogOpening') { errs.push('NATIVE DIALOG'); send('Page.handleJavaScriptDialog', {accept:false}); } };
const send = (method, params={}) => new Promise(r => { waiting.set(++id, r); ws.send(JSON.stringify({id, method, params})); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const js = async c => (await send('Runtime.evaluate', {expression: c, returnByValue: true})).result?.result?.value;
await send('Page.enable'); await send('Runtime.enable'); await send('Network.enable'); await send('Network.setExtraHTTPHeaders', {headers: {'Accept-Language':'ar'}});
const probe = `(()=>{const W=document.documentElement.clientWidth;const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'};
const scroller=e=>{for(let p=e.parentElement;p&&p!==document.body;p=p.parentElement){const o=getComputedStyle(p).overflowX;if(o==='auto'||o==='scroll'||o==='hidden')return true}return false};
const main=document.querySelector('main')||document.body;const els=[...main.querySelectorAll('*')].filter(vis);
const out=els.filter(e=>{const r=e.getBoundingClientRect();return (r.right>W+2||r.left<-2)&&!scroller(e)&&e.children.length===0}).slice(0,4).map(e=>e.tagName+':'+(e.innerText||e.getAttribute('name')||e.className||'').toString().slice(0,30));
const clip=[...main.querySelectorAll('.btn,button')].filter(vis).filter(b=>[...b.childNodes].some(n=>{if(n.nodeType!==3||!n.textContent.trim())return false;const g=document.createRange();g.selectNodeContents(n);const t=g.getBoundingClientRect(),r=b.getBoundingClientRect();return t.left<r.left-1||t.right>r.right+1||t.height>r.height+1})).slice(0,4).map(b=>b.innerText.trim().slice(0,25));
const small=[...main.querySelectorAll('a.btn,button,input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]),select')].filter(vis).filter(e=>e.getBoundingClientRect().height<32).length;
const narrow=[...main.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]),select,textarea')].filter(vis).filter(e=>e.getBoundingClientRect().width<70).map(e=>e.name||e.tagName).slice(0,4);
const tiny=els.filter(e=>e.children.length===0&&(e.innerText||'').trim().length>2&&parseFloat(getComputedStyle(e).fontSize)<11).length;
return {pageOverflow:document.documentElement.scrollWidth>W+1,sw:document.documentElement.scrollWidth,out,clip,small,narrow,tiny,h:document.documentElement.scrollHeight}})()`;
const results = [];
for (const [who, list] of Object.entries(cfg.pages)) {
  await send('Network.clearBrowserCookies');
  if (cfg.sessions[who]) await send('Network.setCookie', {name:'bananauto_session', value: cfg.sessions[who], url: base});
  for (const [name, url] of list) for (const [mode, width, height] of (process.env.W1024?[['desk',1024,800]]:[['desk',1366,850],['mob',390,844]])) {
    await send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor:1, mobile: mode==='mob'});
    errs = []; status = 0; await send('Page.navigate', {url: base+url});
    await sleep(350); for (let i=0;i<50;i++){ if (await js(`document.readyState==='complete'`)) break; await sleep(120);} await sleep(500);
    const r = await js(probe); const fname = `${mode}-${name.replace(/:/g,'_')}`;
    const h = Math.min(r?.h || height, mode==='mob'?3200:2400);
    const shot = await send('Page.captureScreenshot', {captureBeyondViewport:true, clip:{x:0,y:0,width,height:h,scale:1}});
    if (shot.result) writeFileSync(`/tmp/ba_qa/shots/${fname}.png`, Buffer.from(shot.result.data,'base64'));
    results.push({who, name, mode, status, ...r, errs});
  }
}
writeFileSync('/tmp/ba_qa/crawl-results.json', JSON.stringify(results, null, 1));
for (const r of results) { const f = [];
  if (r.status !== 200 && !(r.name==='pub_404' && r.status===404)) f.push('HTTP '+r.status); if (r.pageOverflow) f.push('PAGE-OVERFLOW sw='+r.sw); if (r.out?.length) f.push('out='+JSON.stringify(r.out)); if (r.clip?.length) f.push('clip='+JSON.stringify(r.clip)); if (r.narrow?.length) f.push('narrow='+JSON.stringify(r.narrow)); if (r.errs.length) f.push('errs='+JSON.stringify([...new Set(r.errs)].slice(0,3)));
  if (r.mode==='mob' && r.small>3) f.push('smallTargets='+r.small); if (f.length) console.log(r.mode, r.name, f.join(' ')); }
console.log('visited', results.length); chrome.kill(); process.exit(0);
