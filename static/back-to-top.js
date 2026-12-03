(()=>{
  const button=document.createElement('button');
  button.type='button';button.className='trip-back-to-top';button.hidden=true;
  button.setAttribute('aria-label','맨 위로 가기');
  button.innerHTML='<span aria-hidden="true">↑</span> 맨 위로';
  document.body.appendChild(button);
  const update=()=>{button.hidden=!(document.documentElement.scrollHeight-innerHeight>600&&scrollY>Math.max(300,innerHeight*.5));};
  button.addEventListener('click',()=>{
    if(matchMedia('(prefers-reduced-motion: reduce)').matches)scrollTo(0,0);
    else scrollTo({top:0,behavior:'smooth'});
  });
  addEventListener('scroll',update,{passive:true});addEventListener('resize',update);
  if('ResizeObserver'in window)new ResizeObserver(update).observe(document.body);
  update();
})();
