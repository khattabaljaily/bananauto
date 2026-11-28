/* BananAuto — motion layer: count-up, live clock, cursor spotlight, card tilt, nav progress bar */
(function(){
  var reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  var bar=document.createElement('div');bar.className='nprog';document.body.appendChild(bar);
  document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href]');
    if(!a||a.target||e.metaKey||e.ctrlKey||/^(#|javascript|tel|mailto)/.test(a.getAttribute('href')))return;
    bar.classList.add('run')});
  addEventListener('pageshow',function(){bar.classList.remove('run')});
  if(reduce||document.documentElement.classList.contains("shot"))return;
  document.querySelectorAll('[data-count]').forEach(function(el){
    var to=parseInt(el.dataset.count,10);if(isNaN(to)||to<1)return;var t0=null,d=1100;
    var fmt=el.textContent.trim();var sep=/[,٬]/.test(fmt);
    (function tick(t){if(!t0)t0=t;var p=Math.min((t-t0)/d,1),v=Math.round(to*(1-Math.pow(1-p,3)));
      el.textContent=sep?v.toLocaleString('en-US'):v;if(p<1)requestAnimationFrame(tick);else el.textContent=fmt})(performance.now());
  });
  var clk=document.querySelectorAll('[data-clock]');
  if(clk.length){(function tc(){var n=new Date(),h=n.getHours(),m=String(n.getMinutes()).padStart(2,'0');
    clk.forEach(function(c){c.textContent=h+':'+m});setTimeout(tc,20000)})()}
  document.addEventListener('mousemove',function(e){
    var t=e.target.closest&&e.target.closest('.card,.kpi,.ocard,.deck');if(!t)return;
    var r=t.getBoundingClientRect();t.style.setProperty('--mx',(e.clientX-r.left)+'px');t.style.setProperty('--my',(e.clientY-r.top)+'px');
    if(t.classList.contains('ocard')){var x=(e.clientX-r.left)/r.width-.5,y=(e.clientY-r.top)/r.height-.5;
      t.style.transform='perspective(600px) rotateY('+(x*-7)+'deg) rotateX('+(y*7)+'deg) translateY(-3px)'}
  });
  document.addEventListener('mouseout',function(e){var t=e.target.closest&&e.target.closest('.ocard');if(t&&!t.contains(e.relatedTarget))t.style.transform=''});
})();
