/* BananAuto — auth scene: LC300 at night; lights boot sequence, plate = what you type, lights off on password, hazards on error, ignition on submit */
(function(){
  var g=document.getElementById('garage');if(!g)return;
  var reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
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

  // press the car: dual-tone horn (Land Cruiser style, ~415/495 Hz disc horns) for as long as it is held, with high beam + indicators
  var hit=g.querySelector('.g-hit'),AC=window.AudioContext||window.webkitAudioContext,ac,hornOn=null,t0h=0;
  function hornStart(e){if(e.button>0)return;e.preventDefault();if(hornOn)return;pulse('chirp',1000);on('honk');t0h=performance.now();
    if(!AC)return;ac=ac||new AC();if(ac.state==='suspended')ac.resume();
    var t=ac.currentTime,out=ac.createGain(),lp=ac.createBiquadFilter(),pk=ac.createBiquadFilter(),sh=ac.createWaveShaper(),c=new Float32Array(256);
    for(var i=0;i<256;i++){var x=i/128-1;c[i]=Math.tanh(x*2.6)}sh.curve=c;
    lp.type='lowpass';lp.frequency.value=2600;pk.type='peaking';pk.frequency.value=1150;pk.Q.value=1.2;pk.gain.value=7;
    sh.connect(pk);pk.connect(lp);lp.connect(out);out.connect(ac.destination);
    out.gain.setValueAtTime(0,t);out.gain.linearRampToValueAtTime(.22,t+.018);
    var oscs=[415,417.5,495,498].map(function(f){var o=ac.createOscillator(),v=ac.createGain();o.type='sawtooth';o.frequency.value=f;
      o.frequency.setValueAtTime(f*.97,t);o.frequency.exponentialRampToValueAtTime(f,t+.04);v.gain.value=.3;o.connect(v);v.connect(sh);o.start(t);return o});
    hornOn={out:out,oscs:oscs}}
  function hornStop(){if(!hornOn&&!g.classList.contains('honk'))return;var h=hornOn;hornOn=null;
    var wait=Math.max(0,180-(performance.now()-t0h));   // a tap still gives a short honk
    setTimeout(function(){off('honk');if(!h)return;var t=ac.currentTime;h.out.gain.cancelScheduledValues(t);h.out.gain.setValueAtTime(h.out.gain.value,t);
      h.out.gain.linearRampToValueAtTime(0,t+.06);h.oscs.forEach(function(o){o.stop(t+.08)})},wait)}
  hit.addEventListener('pointerdown',hornStart);
  ['pointerup','pointerleave','pointercancel'].forEach(function(ev){hit.addEventListener(ev,hornStop)});
  addEventListener('blur',hornStop);

  // submit: ignition, then go
  document.querySelectorAll('.auth-form form').forEach(function(f){
    f.addEventListener('submit',function(e){if(reduce||f.dataset.go)return;e.preventDefault();f.dataset.go=1;
      off('shy');on('beam');on('ignite');setTimeout(function(){f.submit()},650)})});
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
