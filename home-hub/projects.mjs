import {fileURLToPath} from 'node:url';
import http from 'node:http';
import {spawn,execFile} from 'node:child_process';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
export function sameOrigin(req){try{return !req.headers.origin||new URL(req.headers.origin).host===req.headers.host;}catch{return false;}}
export async function body(req){let s='';for await(const chunk of req){s+=chunk;if(Buffer.byteLength(s)>32768)throw Error('Request too large');}return JSON.parse(s||'{}');}
export function json(res,status,value){res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(value));}
export function musicText(text,kind){
 if(kind.includes('text/html'))return text.replaceAll('href="/app.css"','href="/music/app.css"').replaceAll('src="/app.js"','src="/music/app.js"').replace('href="/"','href="/#creative"');
 if(kind.includes('javascript'))return text.replaceAll('"/api/','"/music/api/').replaceAll('"/media/','"/music/media/');
 return text;
}
export class Music {
 constructor(root){this.root=root;this.project=process.env.MUSIC_PROJECT||path.resolve(fileURLToPath(new URL('..',import.meta.url)));}
 async ready(){
  if(this.starting)return this.starting;
  this.starting=new Promise((resolve,reject)=>{
   const proc=spawn(path.join(this.project,'.venv/bin/python'),['-u',fileURLToPath(new URL('./music-server.py',import.meta.url)),this.project],{cwd:this.project,env:{...process.env,PATH:path.join(this.project,'.venv/bin')+':/opt/homebrew/bin:/usr/local/bin:'+process.env.PATH},stdio:['ignore','pipe','ignore']});this.proc=proc;
   const timer=setTimeout(()=>{proc.kill();reject(Error('Music Add startup timed out.'));},12000);let data='';
   proc.stdout.on('data',chunk=>{data+=chunk;if(data.includes('\n')){try{const port=JSON.parse(data.split('\n')[0]).port;if(!Number.isInteger(port)||port<1||port>65535)throw Error();this.port=port;clearTimeout(timer);resolve(port);}catch{clearTimeout(timer);reject(Error('Music Add could not start.'));}}});
   proc.on('error',()=>{clearTimeout(timer);reject(Error('Music Add Python runtime is unavailable.'));});
   proc.on('exit',()=>{clearTimeout(timer);this.starting=null;this.port=null;reject(Error('Music Add stopped.'));});
  }).catch(e=>{this.starting=null;throw e;});return this.starting;
 }
 async handle(req,res,url){
  if(url.pathname==='/music'){res.writeHead(302,{Location:'/music/'});res.end();return true;}
  if(!url.pathname.startsWith('/music/'))return false;
  if(!sameOrigin(req)){json(res,403,{error:'Origin rejected'});return true;}
  if(!['GET','POST'].includes(req.method)){json(res,405,{error:'Method not allowed'});return true;}
  const themeAssets={'/music/melee-assets/character-tray.png':['melee-assets/character-tray.png','image/png'],'/music/melee-assets/stage-light.png':['melee-assets/stage-light.png','image/png'],'/music/melee-assets/stage-frame.png':['melee-assets/stage-frame.png','image/png'],'/music/melee-assets/stage-tile.png':['melee-assets/stage-tile.png','image/png'],'/music/melee-assets/menu-music.m4a':['melee-assets/menu-music.m4a','audio/mp4'],'/music/melee-assets/frame.png':['melee-assets/frame.png','image/png'],'/music/melee-assets/menu-lettering.ttf':['melee-assets/menu-lettering.ttf','font/ttf'],'/music/melee-assets/sis-lettering.ttf':['melee-assets/sis-lettering.ttf','font/ttf'],'/music/melee-background.js':['melee-background.js','text/javascript; charset=utf-8'],'/music/melee-assets/menu.dat':['melee-assets/menu.dat','application/octet-stream'],'/music/melee-assets/ring.png':['melee-assets/ring.png','image/png']};
  const asset=themeAssets[url.pathname];
  if(asset&&req.method==='GET'){const bytes=await readFile(path.join(this.root,'public',asset[0]));res.writeHead(200,{'Content-Type':asset[1],'Cache-Control':'no-cache'});res.end(bytes);return true;}
  const target=url.pathname.slice('/music'.length)+url.search;
  if(!/^\/(?:$|app\.(?:js|css)$|api\/(?:jobs\/[^/]+|lookup|prepare|upload|render|recommendations|library)(?:\?|$)|media\/[^/]+\/[^/]+(?:\?|$))/.test(url.pathname.slice('/music'.length))){json(res,404,{error:'Not found'});return true;}
  try{const port=await this.ready();
   await new Promise(resolve=>{
    const headers={...req.headers,host:'127.0.0.1:'+port};delete headers.connection;delete headers['accept-encoding'];
    if(headers.origin)headers.origin='http://127.0.0.1:'+port;
    const upstream=http.request({host:'127.0.0.1',port,path:target,method:req.method,headers},reply=>{
     const kind=reply.headers['content-type']||'';const rewrite=kind.includes('text/html')||kind.includes('javascript');
     const outputHeaders={...reply.headers};delete outputHeaders.connection;delete outputHeaders['transfer-encoding'];
     if(rewrite){delete outputHeaders['content-length'];const chunks=[];reply.on('data',c=>chunks.push(c));reply.on('end',()=>{res.writeHead(reply.statusCode,outputHeaders);res.end(musicText(Buffer.concat(chunks).toString(),kind));resolve();});}
     else{res.writeHead(reply.statusCode,outputHeaders);reply.pipe(res);reply.on('end',resolve);}
     reply.on('error',()=>{res.destroy();resolve();});
    });
    upstream.setTimeout(30000,()=>upstream.destroy());upstream.on('error',()=>{if(!res.headersSent)json(res,502,{error:'Music Add is unavailable. Reload to reconnect.'});else res.destroy();resolve();});
    req.on('aborted',()=>upstream.destroy());req.pipe(upstream);
   });
  }catch(e){json(res,503,{error:e.message});}return true;
 }
 close(){this.proc?.kill();}
}
