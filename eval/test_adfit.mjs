import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source=readFileSync(new URL('../static/adfit.js',import.meta.url),'utf8');
function run(width,host='trip.trendkit.app') {
  let currentWidth=width, resize, scripts=[];
  const ins={dataset:{adUnit:'PC',mUnit:'MOBILE'},style:{},removed:false,remove(){this.removed=true;}};
  const slot={dataset:{},style:{},getBoundingClientRect:()=>({width:currentWidth}),querySelector:()=>ins};
  const document={documentElement:{dataset:{}},querySelectorAll:()=>[slot],getElementById:()=>null,
    querySelector:q=>q.startsWith('script')?scripts[0]:(ins.removed?null:ins),
    createElement:()=>({dataset:{},style:{}}),body:{appendChild:s=>scripts.push(s)}};
  const ctx=vm.createContext({document,location:{hostname:host},ResizeObserver:class{constructor(f){resize=f;}observe(){}},getComputedStyle:()=>({display:'none'})});
  vm.runInContext(source,ctx);
  return {ins,slot,scripts,resizeTo(w){currentWidth=w;resize?.();},again(){vm.runInContext(source,ctx);}};
}
test('actual space chooses approved dimensions before one SDK request',()=>{
  for(const [width,unit,w,h] of [[320,'MOBILE','320','100'],[727,'MOBILE','320','100'],[728,'PC','728','90']]) {
    const r=run(width);
    assert.equal(r.ins.dataset.adUnit,unit);assert.equal(r.ins.dataset.adWidth,w);assert.equal(r.ins.dataset.adHeight,h);
    assert.equal(r.scripts.length,1);r.again();assert.equal(r.scripts.length,1);
  }
});
test('a clipped banner is never requested and preview hosts do not call the SDK',()=>{
  const narrow=run(313);assert.equal(narrow.slot.dataset.adState,'too-narrow');assert.equal(narrow.scripts.length,0);
  const local=run(345,'localhost');assert.equal(local.ins.dataset.adUnit,'MOBILE');assert.equal(local.scripts.length,0);
});
test('resizing hides a banner that no longer fits without generating refreshed impressions',()=>{
  const r=run(800);r.resizeTo(340);assert.equal(r.slot.style.visibility,'hidden');assert.equal(r.scripts.length,1);
  r.resizeTo(800);assert.equal(r.slot.style.visibility,'visible');assert.equal(r.scripts.length,1);
});
