import {spawn} from 'node:child_process';
import {mkdtempSync, readFileSync} from 'node:fs';
const c = JSON.parse(readFileSync('/tmp/ba_qa/dbl.json')), base='http://127.0.0.1:8765';
const chrome = spawn('google-chrome', ['--headless=new','--disable-gpu','--remote-debugging-port=0','--window-size=1366,900','--user-data-dir='+mkdtempSync('/tmp/ba_qa/p-'),'about:blank']);
const wsUrl = await new Promise(ok => chrome.stderr.on('data', d => { const m = String(d).match(/ws:\/\/\S+/); if (m) ok(m[0]); }));
const t = (await (await fetch(`http://127.0.0.1:${new URL(wsUrl).port}/json`)).json()).find(t=>t.type==='page');
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
let id=0; const w=new Map(); let posts=0;
ws.onmessage = m => { const d=JSON.parse(m.data); if(d.id) w.get(d.id)?.(d); if(d.method==='Network.requestWillBeSent' && d.params.request.method==='POST') posts++; };
const send=(method,params={})=>new Promise(r=>{w.set(++id,r);ws.send(JSON.stringify({id,method,params}))});
const sleep=ms=>new Promise(r=>setTimeout(r,ms)); const js=async x=>(await send('Runtime.evaluate',{expression:x,returnByValue:true})).result?.result?.value;
await send('Page.enable'); await send('Network.enable'); await send('Network.setExtraHTTPHeaders',{headers:{'Accept-Language':'ar'}});
await send('Network.setCookie',{name:'bananauto_session',value:c.session,url:base});
async function scenario(label, path, fill, buttonJs, how) {
  await send('Page.navigate',{url:base+path}); await sleep(2500); await js(fill); await sleep(200);
  const box = await js(`(()=>{const b=${buttonJs};b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`); await sleep(300); posts=0;
  const click = async () => { for (const type of ['mousePressed','mouseReleased']) await send('Input.dispatchMouseEvent',{type,x:box.x,y:box.y,button:'left',clickCount:1}); };
  if (how==='mouse') { await click(); await sleep(90); await click(); }
  else { await js(`(()=>{const b=${buttonJs};b.form.querySelector('input:not([type=hidden]):not([type=checkbox])').focus()})()`); for (let i=0;i<2;i++){ for (const type of ['keyDown','keyUp']) await send('Input.dispatchKeyEvent',{type,key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:type==='keyDown'?'\r':''}); await sleep(60);} }
  await sleep(2500); console.log(label, how, '-> POST requests sent by the browser:', posts);
}
const setv = (n,v) => `document.querySelector('main [name="${n}"]').value=${JSON.stringify(String(v))};`;
await scenario('partial payment', `/invoices/${c.inv}/`, setv('amount',100), `document.querySelector('form[action$="/pay/"] button')`, 'mouse');
await scenario('partial payment', `/invoices/${c.inv}/`, setv('amount',100), `document.querySelector('form[action$="/pay/"] button')`, 'enter');
await scenario('stock purchase', `/inventory/move/`, setv('part',c.part)+setv('quantity',1)+setv('unit_cost',20)+`const s=document.querySelector('[name=cashbox]');s.value='${c.box}';`, `document.querySelector('main form [name=quantity]').form.querySelector('button')`, 'mouse');
await scenario('expense', `/expenses/`, setv('amount',7), `document.querySelector('form.recform button')`, 'mouse');
chrome.kill(); process.exit(0);
