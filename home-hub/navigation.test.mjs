import test from 'node:test';import assert from 'node:assert/strict';import vm from 'node:vm';import {readFileSync} from 'node:fs';
test('screen router hides initial panels immediately and preserves nodes while exiting',()=>{
 const file=readFileSync(new URL('../music_add/static/app.js',import.meta.url),'utf8');const start=file.indexOf('function createHubScreens('),end=file.indexOf('\n const main=',start);const source=file.slice(start,end);let swaps=0,commit;
 class Element{children=[];hidden=false;disabled=false;attributes={};classList={add(){}};append(...nodes){this.children.push(...nodes)}setAttribute(k,v){this.attributes[k]=v}}
 const root=new Element(),first=new Element(),second=new Element(),w={HubTransitionSwap(fn){swaps++;commit=fn},addEventListener(){},removeEventListener(){},dispatchEvent(){}};
 const context={window:w,document:{createElement:()=>new Element()},location:{hash:''},Event:class{}};vm.createContext(context);vm.runInContext(source+'\nthis.make=createHubScreens;',context);
 const router=context.make(root,[{id:'one',label:'One',nodes:[first]},{id:'two',label:'Two',nodes:[second]}]);assert.equal(swaps,0);assert.equal(router.panels.get('one').hidden,false);assert.equal(router.panels.get('two').hidden,true);router.select('two',true);assert.equal(swaps,1);assert.equal(router.panels.get('one').hidden,false);commit();assert.equal(router.panels.get('one').hidden,true);assert.equal(router.panels.get('two').hidden,false);assert.equal(router.panels.get('two').children[0],second);
});

test('legacy music routes share search and discovery without detaching the editor',()=>{
 const file=readFileSync(new URL('../music_add/static/app.js',import.meta.url),'utf8');const start=file.indexOf('function createHubScreens('),end=file.indexOf('\n const main=',start);const source=file.slice(start,end);
 class Element{children=[];hidden=false;attributes={};classList={add(){}};append(...nodes){this.children.push(...nodes)}setAttribute(k,v){this.attributes[k]=v}}
 for(const hash of ['#trim','#details','#add','#discover']){
  const root=new Element(),workspace=new Element(),discover=new Element(),events={};
  const context={document:{createElement:()=>new Element()},window:{addEventListener:(n,f)=>events[n]=f,dispatchEvent(){}},location:{hash},Event:class{}};vm.createContext(context);vm.runInContext(source+'\nthis.make=createHubScreens;',context);
  const router=context.make(root,[{id:'search',label:'Search',nodes:[discover]},{id:'edit',label:'Edit Song',nodes:[workspace]}]);
  const expected=['#add','#discover'].includes(hash)?'search':'edit';
  assert.equal(router.panels.get(expected).hidden,false);
  router.select('search');assert.equal(router.panels.get('search').children[0],discover);router.select('edit');assert.equal(router.panels.get('edit').children[0],workspace);assert.equal(router.panels.get('edit').hidden,false);
 }
});


test('the editor supplies a stage scene through the adapter interface',()=>{
 const window={addEventListener(){}},document={querySelector:selector=>selector==='#search-form'?{}:null};
 vm.runInNewContext(readFileSync(new URL('./theme/scene.js',import.meta.url),'utf8'),{window,document});
 const scene=window.HubSceneAdapter.resolve({panel:{},label:'Details'});
 assert.equal(scene.kind,'stage');assert.equal(scene.title,'Details');
});
