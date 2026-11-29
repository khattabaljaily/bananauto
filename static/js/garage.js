/* BananAuto — auth scene: LC300 at night; lights boot sequence, plate = what you type, lights off on password, hazards on error, ignition on submit */
(function(){
  var g=document.getElementById('garage');if(!g)return;
  var reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  // touch screens: no autofocus (it opens the keyboard and scrolls the page down to the form); the car stays on screen until the user taps a field
  if(matchMedia('(pointer:coarse)').matches||navigator.maxTouchPoints>0||innerWidth<=1000){
    var tapped=false;
    document.querySelectorAll('[autofocus]').forEach(function(e){e.removeAttribute('autofocus')});
    addEventListener('pointerdown',function(){tapped=true},{once:true,capture:true});
    [0,150,600].forEach(function(t){setTimeout(function(){var a=document.activeElement;if(!tapped&&a&&a.matches&&a.matches('input,textarea,select'))a.blur();if(!tapped)scrollTo(0,0)},t)})}
  function on(c){g.classList.add(c)}function off(c){g.classList.remove(c)}
  function pulse(c,ms){off(c);void g.offsetWidth;on(c);clearTimeout(pulse[c]);pulse[c]=setTimeout(function(){off(c)},ms)}
  function neon(){document.body.classList.add('neon-on')}

  var hasErr=!!document.querySelector('.auth-err,.af.bad');
  if(reduce){on('moon');neon();on('drl');on('beam')}
  else{
    setTimeout(function(){on('moon')},200);
    setTimeout(neon,1400);
    setTimeout(function(){on('drl')},1900);
    setTimeout(function(){on('beam');if(hasErr)pulse('hazard',3200)},2500);
  }

  // licence plate mirrors what you type
  var plate=document.getElementById('g-plate'),def=plate.textContent;
  var who=document.querySelector('input[name=workshop_name],input[name=username],input[name=email]');
  function setPlate(v){v=(v||'').trim().split('@')[0].slice(0,12);plate.textContent=v?v.toUpperCase():def;plate.classList.toggle('long',plate.textContent.length>7)}
  if(who){setPlate(who.value);who.addEventListener('input',function(){setPlate(who.value);pulse('key',120)})}

  // password: lights off; showing the password brings them half back
  document.querySelectorAll('input[type=password]').forEach(function(pw){
    function sync(){var f=document.activeElement===pw;g.classList.toggle('shy',f);g.classList.toggle('peek',f&&pw.type==='text')}
    pw.addEventListener('focus',sync);pw.addEventListener('blur',function(){setTimeout(sync,0)});
    var eye=pw.parentNode.querySelector('[data-eye]');if(eye)eye.addEventListener('click',function(){setTimeout(function(){pw.focus();sync()},0)});
  });

  // press the car: the real Land Cruiser horn, two quick beeps (ti-teet) with an echo tail, headlights flash on each beep
  var hit=g.querySelector('.g-hit'),horn=new Audio(g.dataset.horn);horn.preload='auto';horn.volume=.9;
  hit.addEventListener('pointerdown',function(e){if(e.button>0)return;e.preventDefault();
    try{horn.currentTime=0;var p=horn.play();if(p&&p.catch)p.catch(function(){})}catch(x){}
    pulse('chirp',1000);[[10,150],[235,405]].forEach(function(b){setTimeout(function(){on('honk')},b[0]);setTimeout(function(){off('honk')},b[1])})});

  // submit: ignition, then go
  document.querySelectorAll('.auth-form form').forEach(function(f){
    f.addEventListener('submit',function(e){if(reduce||f.dataset.go)return;e.preventDefault();f.dataset.go=1;
      off('shy');on('beam');on('ignite');setTimeout(function(){if(window.BaSpinner&&navigator.onLine)BaSpinner.show();f.submit()},650)})});
  addEventListener('pageshow',function(e){if(e.persisted){off('ignite');document.querySelectorAll('form[data-go]').forEach(function(f){delete f.dataset.go})}});

  if(reduce)return;
  document.addEventListener('mousemove',function(e){
    g.style.setProperty('--px',(e.clientX/innerWidth-.5).toFixed(3));g.style.setProperty('--py',(e.clientY/innerHeight-.5).toFixed(3))});

  // blowing sand: plays once per visit (first page load of the session), then fades away
  var seen;try{seen=sessionStorage.getItem('baSand');sessionStorage.setItem('baSand','1')}catch(x){}
  if(seen)return;
  var cv=g.querySelector('.g-dust'),cx=cv.getContext('2d'),dots=[],w,h,dpr=Math.min(devicePixelRatio||1,2);
  var lamps=g.querySelectorAll('.g-glow');
  function size(){w=g.clientWidth;h=g.clientHeight;cv.width=w*dpr;cv.height=h*dpr;cx.setTransform(dpr,0,0,dpr,0,0)}
  size();addEventListener('resize',size);
  for(var i=0;i<80;i++)dots.push({x:Math.random(),y:Math.random(),r:Math.random()*1.4+.3,vx:-Math.random()*.00025-.00004,vy:(Math.random()-.5)*.0001});
  var t0=performance.now(),LIFE=7500;
  (function frame(t){
    var k=Math.min(1,(LIFE-(t-t0))/2000);if(k<=0){cx.clearRect(0,0,w,h);cv.remove();return}
    if(!g.offsetParent){requestAnimationFrame(frame);return}
    cx.clearRect(0,0,w,h);
    var lit=g.classList.contains('beam')&&!g.classList.contains('shy'),gr=g.getBoundingClientRect(),
        a1=lamps[0].getBoundingClientRect(),a2=lamps[1].getBoundingClientRect(),
        l1=a1.left+a1.width/2-gr.left,l2=a2.left+a2.width/2-gr.left,ly=a1.top+a1.height/2-gr.top;
    dots.forEach(function(d){d.x=(d.x+d.vx+1)%1;d.y=(d.y+d.vy+1)%1;var x=d.x*w,y=d.y*h,a=.06;
      if(lit&&y>ly-30&&x<l2+60){var s=Math.max(0,1-Math.min(Math.abs(x-l1),Math.abs(x-l2))/(90+(y-ly)*.8));a+=s*.75}
      cx.globalAlpha=a*k;cx.fillStyle='#fff0d2';cx.beginPath();cx.arc(x,y,d.r,0,6.283);cx.fill()});
    requestAnimationFrame(frame)})(t0);
})();
