/* BananAuto — auth garage: lights boot sequence, car reacts to the form (plate = username, eyes shut on password, hazards on error, ignition on submit) */
(function(){
  var g=document.getElementById('garage');if(!g)return;
  var reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
  function on(c){g.classList.add(c)}function off(c){g.classList.remove(c)}
  function pulse(c,ms){off(c);void g.offsetWidth;on(c);clearTimeout(pulse[c]);pulse[c]=setTimeout(function(){off(c)},ms)}

  // honeycomb ceiling: 3 rows of hex outlines
  var svg=g.querySelector('.g-ceil'),NS='http://www.w3.org/2000/svg',cells=[],R=34,W=R*Math.sqrt(3);
  for(var row=0;row<3;row++)for(var col=-1;col<12;col++){
    var cx=col*W+(row%2?W/2:0),cy=20+row*R*1.5,d='';
    for(var k=0;k<6;k++){var a=Math.PI/180*(60*k-30);d+=(k?'L':'M')+(cx+R*.9*Math.cos(a)).toFixed(1)+' '+(cy+R*.9*Math.sin(a)).toFixed(1)}
    var p=document.createElementNS(NS,'path');p.setAttribute('d',d+'Z');svg.appendChild(p);cells.push(p)}

  var hasErr=!!document.querySelector('.auth-err,.af.bad');
  function lightsOn(){cells.forEach(function(c){c.classList.add('on')});on('ceil');document.body.classList.add('neon-on');on('drl');on('beam')}
  if(reduce){lightsOn()}
  else{
    cells.slice().sort(function(){return Math.random()-.5}).forEach(function(c,i){
      setTimeout(function(){c.classList.add('on','flick')},300+i*38+Math.random()*200)});
    setTimeout(function(){on('ceil')},700);
    setTimeout(function(){document.body.classList.add('neon-on')},2000);
    setTimeout(function(){on('drl')},2600);
    setTimeout(function(){on('beam');if(hasErr)pulse('hazard',3200)},3300);
  }

  // licence plate mirrors what you type
  var plate=document.getElementById('g-plate'),def=plate.textContent;
  var who=document.querySelector('input[name=workshop_name],input[name=username],input[name=email]');
  function setPlate(v){v=(v||'').trim().split('@')[0].slice(0,14);plate.textContent=v?v.toUpperCase():def;
    if(plate.textContent.length>7)plate.setAttribute('textLength',132);else plate.removeAttribute('textLength')}
  if(who){plate.setAttribute('lengthAdjust','spacingAndGlyphs');setPlate(who.value);
    who.addEventListener('input',function(){setPlate(who.value);pulse('key',140)})}

  // password: the car closes its eyes; showing the password lets it peek
  document.querySelectorAll('input[type=password]').forEach(function(pw){
    function sync(){var f=document.activeElement===pw||document.activeElement&&document.activeElement.closest('.afi')===pw.parentNode;
      g.classList.toggle('shy',!!f);g.classList.toggle('peek',!!f&&pw.type==='text')}
    pw.addEventListener('focus',sync);pw.addEventListener('blur',function(){setTimeout(sync,0)});
    var eye=pw.parentNode.querySelector('[data-eye]');if(eye)eye.addEventListener('click',function(){setTimeout(function(){pw.focus();sync()},0)});
  });

  // click the car: lock chirp
  g.querySelector('.g-car').addEventListener('click',function(){pulse('chirp',1000)});

  // submit: ignition, then go
  document.querySelectorAll('.auth-form form').forEach(function(f){
    f.addEventListener('submit',function(e){if(reduce||f.dataset.go)return;e.preventDefault();f.dataset.go=1;
      off('shy');on('beam');on('ignite');setTimeout(function(){f.submit()},650)})});
  addEventListener('pageshow',function(e){if(e.persisted){off('ignite');document.querySelectorAll('form[data-go]').forEach(function(f){delete f.dataset.go})}});

  if(reduce)return;
  // parallax
  document.addEventListener('mousemove',function(e){
    g.style.setProperty('--px',(e.clientX/innerWidth-.5).toFixed(3));g.style.setProperty('--py',(e.clientY/innerHeight-.5).toFixed(3))});

  // dust motes, brighter inside the headlight beams
  var cv=g.querySelector('.g-dust'),cx2=cv.getContext('2d'),dots=[],w,h,dpr=Math.min(devicePixelRatio||1,2);
  function size(){w=g.clientWidth;h=g.clientHeight;cv.width=w*dpr;cv.height=h*dpr;cx2.setTransform(dpr,0,0,dpr,0,0)}
  size();addEventListener('resize',size);
  for(var i=0;i<70;i++)dots.push({x:Math.random(),y:Math.random(),r:Math.random()*1.4+.3,vx:(Math.random()-.5)*.00012,vy:-Math.random()*.00016-.00003});
  var car=g.querySelector('.g-car');
  (function frame(){
    if(!g.offsetParent){requestAnimationFrame(frame);return}
    cx2.clearRect(0,0,w,h);
    var lit=g.classList.contains('beam')&&!g.classList.contains('shy'),cr=car.getBoundingClientRect(),gr=g.getBoundingClientRect(),
        ly=cr.top-gr.top+cr.height*.455,l1=cr.left-gr.left+cr.width*.162,l2=cr.left-gr.left+cr.width*.838;
    dots.forEach(function(d){d.x=(d.x+d.vx+1)%1;d.y=(d.y+d.vy+1)%1;var x=d.x*w,y=d.y*h,a=.08;
      if(lit&&y>ly-40){var s=Math.max(0,1-Math.min(Math.abs(x-l1),Math.abs(x-l2))/(120+(y-ly)*.9));a+=s*.8}
      cx2.globalAlpha=a;cx2.fillStyle='#fff3d6';cx2.beginPath();cx2.arc(x,y,d.r,0,6.283);cx2.fill()});
    requestAnimationFrame(frame)})();
})();
