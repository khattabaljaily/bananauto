import {spawn} from 'node:child_process';
import {writeFileSync, mkdtempSync, readFileSync} from 'node:fs';
const c = JSON.parse(readFileSync('/tmp/ba_qa/ui.json')), base='http://127.0.0.1:8765';
const chrome = spawn('google-chrome', ['--headless=new','--disable-gpu','--remote-debugging-port=0','--user-data-dir='+mkdtempSync('/tmp/ba_qa/p-'),'about:blank']);
const wsUrl = await new Promise(ok => chrome.stderr.on('data', d => { const m = String(d).match(/ws:\/\/\S+/); if (m) ok(m[0]); }));
const t = (await (await fetch(`http://127.0.0.1:${new URL(wsUrl).port}/json`)).json()).find(t=>t.type==='page');
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r);
let id=0; const w=new Map(); const errs=[];
ws.onmessage=m=>{const d=JSON.parse(m.data); if(d.id) w.get(d.id)?.(d);
 if(d.method==='Runtime.exceptionThrown') errs.push((d.params.exceptionDetails.exception?.description||'').split('\n')[0]);
 if(d.method==='Page.javascriptDialogOpening'){errs.push('NATIVE DIALOG'); send('Page.handleJavaScriptDialog',{accept:false});}};
const send=(method,params={})=>new Promise(r=>{w.set(++id,r);ws.send(JSON.stringify({id,method,params}))}); const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const js=async x=>(await send('Runtime.evaluate',{expression:x,returnByValue:true})).result?.result?.value;
await send('Page.enable'); await send('Runtime.enable'); await send('Network.enable'); await send('Network.setCacheDisabled',{cacheDisabled:true});
await send('Network.setExtraHTTPHeaders',{headers:{'Accept-Language':'ar'}});
await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
async function as(who){ await send('Network.clearBrowserCookies'); await send('Network.setCookie',{name:'bananauto_lang',value:'ar',url:base}); if(who) await send('Network.setCookie',{name:'bananauto_session',value:c.sessions[who],url:base}); }
async function go(u){ await send('Page.navigate',{url:base+u}); await sleep(1600); }
async function shot(n){ writeFileSync(`/tmp/ba_qa/shots/ui-${n}.png`, Buffer.from((await send('Page.captureScreenshot')).result.data,'base64')); }
async function click(sel, label){
  const box = await js(`(()=>{const b=${sel};if(!b)return null;b.scrollIntoView({block:'center'});return 1})()`);
  if(!box){console.log('   MISSING', label); return false;} await sleep(500);
  const p = await js(`(()=>{const r=(${sel}).getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);
  for (const type of ['mousePressed','mouseReleased']) await send('Input.dispatchMouseEvent',{type,x:p.x,y:p.y,button:'left',clickCount:1});
  await sleep(1700); return true; }
const state = () => js(`[document.querySelector('.ohead .badge, .pagehead .badge')?.innerText||'', [...document.querySelectorAll('.msg')].map(m=>m.innerText.trim()).join(' | '), document.querySelector('dialog.bam')?.innerText.replace(/\\n+/g,' / ')||''].join('  ‖  ')`);
const step = code => `[...document.querySelectorAll('.steps form')].find(f=>f.status.value==='${code}')?.querySelector('button')`;
await as('boss'); console.log('== stage buttons'); await go(`/orders/${c.a}/`); console.log(' start', await state());
for (const s of ['quoted','approved','in_progress','ready']) { await click(step(s), s); console.log(' ',s,'->', await state()); }
console.log('  disabled now:', await js(`[...document.querySelectorAll('.steps form')].filter(f=>f.querySelector('button').disabled).map(f=>f.status.value).join(',')`)); await shot('stages');
console.log('== customer rejects'); await as(null); await go(`/t/${c.b_token}/`); await click(`document.querySelector('details.reject summary')`,'summary'); await js(`document.querySelector('[name=why]').value='السعر مرتفع'`); await click(`document.querySelector('details.reject button')`,'reject'); console.log(' dialog', await state()); await shot('reject-dialog'); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok'); await shot('reject-after'); console.log(' after', await js(`document.body.innerText.slice(0,200).replace(/\\n+/g,' / ')`));
await as('boss'); await go(`/orders/${c.b}/`); console.log(' staff order page badge', await state()); console.log(' staff sees', await state(), await js(`document.body.innerText.includes('العميل رفض عرض السعر')`));
console.log('== technician'); await as('tech'); await go(`/orders/${c.c}/`); await shot('tech-start'); await click(`document.querySelector('main button.btn.amber')`,'start'); console.log(' ', await state()); await click(`document.querySelector('main button.btn.amber')`,'finish'); console.log(' ', await state()); await shot('tech-ready'); console.log('  more moves left:', await js(`!!document.querySelector('main button.btn.amber')`));
console.log('== refund then cancel'); await as('boss'); await go(`/orders/${c.d}/`);
await js(`document.querySelector('.cancelf [name=reason]').value='العميل تراجع'`); await click(`document.querySelector('.cancelf button')`,'cancel'); console.log(' dialog', await state()); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok'); console.log(' cancel while paid ->', await state()); await shot('cancel-refused');
await go(`/invoices/${c.inv}/`); await click(`document.querySelector('details.refund summary')`,'refund summary'); await js(`document.querySelector('details.refund [name=amount]').value='100'`); await shot('refund-form'); await click(`document.querySelector('details.refund button')`,'refund'); console.log(' dialog', await state()); await shot('refund-dialog'); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok'); console.log(' refunded ->', await state()); await shot('refund-after');
await go(`/orders/${c.d}/`); await click(`document.querySelector('.cancelf button')`,'cancel no reason'); console.log(' no reason ->', await state()); await shot('cancel-noreason'); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok');
await go(`/orders/${c.d}/`); await js(`document.querySelector('.cancelf [name=reason]').value='العميل تراجع'`); await click(`document.querySelector('.cancelf button')`,'cancel'); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok'); console.log(' cancelled ->', await state()); await shot('cancelled');
console.log('== delete buttons');
for (const [n,u] of [['free',`/customers/${c.free}/edit/`],['used',`/customers/${c.used}/edit/`]]) { await go(u); console.log(' ',n, await js(`(()=>{const f=[...document.querySelectorAll('form')].find(f=>/delete/.test(f.action)&&f.closest('main'));return f?'delete form: '+f.innerText.trim():'no delete form: '+([...document.querySelectorAll('main p, main .muted')].map(e=>e.innerText).filter(x=>x.includes('الحذف'))[0]||'')})()`)); await shot('del-'+n);
  if(n==='free'){ await go(u); await click(`[...document.querySelectorAll('main form')].find(f=>/delete/.test(f.action))?.querySelector('button')`,'delete'); console.log('  dialog', await state()); await shot('del-dialog'); await click(`document.querySelector('dialog.bam .bam-ok')`,'ok'); console.log('  after', await js(`location.pathname`), await state()); } }
console.log('JS errors / native dialogs:', errs.length ? errs : 'none');
chrome.kill(); process.exit(0);
