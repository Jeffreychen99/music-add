import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {Music,musicText,sameOrigin} from './projects.mjs';
test('music prefix transforms preserve token and media links',()=>{
 assert.equal(musicText('fetch("/api/jobs/" + id);const media="/media/";','text/javascript'),'fetch("/music/api/jobs/" + id);const media="/music/media/";');
 assert.match(musicText('<script src="/app.js"></script><a href="/">Home</a>','text/html'),/\/music\/app.js/);
 assert.equal(sameOrigin({headers:{host:'hub.test',origin:'https://evil.test'}}),false);
 assert.equal(sameOrigin({headers:{host:'hub.test',origin:'null'}}),false);
});
test('music proxy preserves POST and byte ranges, blocks foreign origins',async()=>{
 const upstream=http.createServer((req,res)=>{
  if(req.url==='/?job=resume'){res.writeHead(200,{'Content-Type':'text/html'});res.end('<main>Resume editor</main>');}
  else if(req.url==='/app.js'){res.writeHead(200,{'Content-Type':'text/javascript'});res.end('fetch("/api/jobs/1")');}
  else if(req.url==='/media/1/preview.mp3?token=test'){assert.equal(req.headers.range,'bytes=1-3');res.writeHead(206,{'Content-Type':'audio/mpeg','Content-Range':'bytes 1-3/4'});res.end('bcd');}
  else{assert.equal(req.method,'POST');assert.equal(req.headers.origin,'http://127.0.0.1:'+upstream.address().port);let body='';req.on('data',c=>body+=c);req.on('end',()=>{res.writeHead(202,{'Content-Type':'application/json'});res.end(body);});}
 });await new Promise(r=>upstream.listen(0,'127.0.0.1',r));
 const music=new Music('/tmp');music.ready=async()=>upstream.address().port;
 const proxy=http.createServer((req,res)=>music.handle(req,res,new URL(req.url,'http://localhost')));await new Promise(r=>proxy.listen(0,'127.0.0.1',r));const base='http://127.0.0.1:'+proxy.address().port;
 try{
  assert.equal(await (await fetch(base+'/music/?job=resume')).text(),'<main>Resume editor</main>');
  assert.equal((await fetch(base+'/music/private-file?job=resume')).status,404);
  assert.equal(await (await fetch(base+'/music/app.js')).text(),'fetch("/music/api/jobs/1")');
  const range=await fetch(base+'/music/media/1/preview.mp3?token=test',{headers:{Range:'bytes=1-3'}});assert.equal(range.status,206);assert.equal(await range.text(),'bcd');
  const post=await fetch(base+'/music/api/render',{method:'POST',headers:{Origin:base,'Content-Type':'application/json'},body:'{"preview":true}'});assert.equal(post.status,202);assert.deepEqual(await post.json(),{preview:true});
  assert.equal((await fetch(base+'/music/api/render',{method:'POST',headers:{Origin:'https://evil.test'}})).status,403);
 }finally{proxy.closeAllConnections();upstream.closeAllConnections();await Promise.all([new Promise(r=>proxy.close(r)),new Promise(r=>upstream.close(r))]);}
});
