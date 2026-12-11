// Print reviewed local HTML with tagged content, bookmarks and numbered footers.
import {spawn} from 'node:child_process';
import {mkdtempSync, writeFileSync, readFileSync} from 'node:fs';
import {rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
const WebSocketClient=globalThis.WebSocket||createRequire(import.meta.url)('undici').WebSocket;
const output=resolve(process.argv[2]);
const profile=mkdtempSync(join(tmpdir(),'hymosim-manual-print-'));
const escapeHtml=value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const browser=spawn(process.env.DOCUMENT_BROWSER||'google-chrome',['--headless','--no-sandbox','--disable-gpu','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:['ignore','ignore','pipe']});
let socket;
try {
 const endpoint=await new Promise((resolve,reject)=>{
  let text='';const timer=setTimeout(()=>reject(Error('Browser startup timed out')),15000);
  browser.stderr.on('data',chunk=>{text+=chunk;const match=text.match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match){clearTimeout(timer);resolve(match[1]);}});
  browser.once('error',reject);browser.once('exit',code=>reject(Error('Browser exited '+code)));
 });
 socket=new WebSocketClient(endpoint);await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
 let sequence=0;const pending=new Map();
 socket.addEventListener('message',event=>{const message=JSON.parse(event.data),request=pending.get(message.id);if(!request)return;pending.delete(message.id);clearTimeout(request.timer);message.error?request.reject(Error(JSON.stringify(message.error))):request.resolve(message.result);});
 const call=(method,params={},sessionId)=>new Promise((resolve,reject)=>{const id=++sequence,timer=setTimeout(()=>reject(Error('CDP timeout: '+method)),45000);pending.set(id,{resolve,reject,timer});socket.send(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})}));});
 for(const language of ['en','de']){
  const manual=JSON.parse(readFileSync(join(output,`manual.${language}.json`),'utf8'));
  const {targetId}=await call('Target.createTarget',{url:'about:blank'});
  const {sessionId}=await call('Target.attachToTarget',{targetId,flatten:true});
  await call('Page.enable',{},sessionId);
  await call('Page.navigate',{url:pathToFileURL(join(output,`manual.${language}.html`)).href},sessionId);
  for(let i=0;i<100;i++){
   const value=await call('Runtime.evaluate',{expression:'document.readyState',returnByValue:true},sessionId);
   if(value.result.value==='complete')break;
   if(i===99)throw Error('Document load timed out');
   await new Promise(resolve=>setTimeout(resolve,100));
  }
  await call('Runtime.evaluate',{expression:'Promise.all([document.fonts.ready,...Array.from(document.images,image=>image.decode())])',awaitPromise:true},sessionId);
  const footer=`<div style="font:8px sans-serif;color:#4c6580;width:100%;margin:0 17mm;display:flex;justify-content:space-between"><span>${escapeHtml(manual.brand||'HyMoSim')} · ${language.toUpperCase()} · ${escapeHtml(manual.date)}</span><span class="pageNumber"></span></div>`;
  const pdf=await call('Page.printToPDF',{printBackground:true,preferCSSPageSize:true,displayHeaderFooter:true,headerTemplate:'<div></div>',footerTemplate:footer,generateTaggedPDF:true,generateDocumentOutline:true},sessionId);
  writeFileSync(join(output,`burgwaldhydro-manual.${language}.pdf`),Buffer.from(pdf.data,'base64'));
  await call('Target.closeTarget',{targetId});
  console.log('Printed',language.toUpperCase());
 }
 await call('Browser.close');
}finally{
 socket?.close();
 if(browser.exitCode===null&&browser.pid){
  await Promise.race([new Promise(resolve=>browser.once('exit',resolve)),new Promise(resolve=>setTimeout(resolve,2000))]);
  if(browser.exitCode===null){browser.kill();await new Promise(resolve=>browser.once('exit',resolve));}
 }
 await rm(profile,{recursive:true,force:true,maxRetries:10,retryDelay:200});
}
