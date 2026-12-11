"use strict";
const manualNode=id=>document.getElementById(id);
let manualRevision=0, manualDocument;
const manualText=(id,key,values={})=>appI18n.set(manualNode(id),()=>appI18n.t(key,values));
function filterManual(){
 const query=manualNode('manual-search').value.trim().toLocaleLowerCase(appI18n.language);
 let shown=0;
 for(const section of document.querySelectorAll('.manual-chapter')){
  const matches=!query||section.textContent.toLocaleLowerCase(appI18n.language).includes(query);
  section.hidden=!matches;if(matches)shown++;
 }
 manualText('manual-count',shown?'Showing {shown} of {total} chapters':'No matching chapters',shown?{shown,total:manualDocument.chapters.length}:{});
}
function showManualTarget(){
 const identifier=decodeURIComponent(location.hash.slice(1));
 if(!identifier)return;
 const target=document.getElementById(identifier);
 if(!target||!manualNode('manual-content').contains(target))return;
 manualNode('manual-search').value='';filterManual();
 target.scrollIntoView({block:'start'});
 const chapter=target.closest('.manual-chapter');
 for(const link of manualNode('manual-toc').querySelectorAll('a')){
  if(link.hash==='#'+chapter.id)link.setAttribute('aria-current','location');else link.removeAttribute('aria-current');
 }
}
async function loadManual(){
 const revision=++manualRevision,language=appI18n.language;
 manualNode('manual-content').setAttribute('aria-busy','true');manualNode('manual-error').hidden=true;
 try{
  const response=await workspaceFetch('/manual/'+language+'.json');
  if(!response.ok)throw Error('The manual is unavailable.');
  const document=await response.json();
  if(revision!==manualRevision)return;
  manualDocument=document;
  manualNode('manual-title').textContent=document.title;manualNode('manual-subtitle').textContent=document.subtitle;
  manualText('manual-revision','Snapshot {date} · {count} source records · Revision {revision}',{date:document.date,count:document.source_count,revision:document.revision});
  const pdf=manualNode('manual-pdf');pdf.href=document.pdf;pdf.download='burgwaldhydro-manual.'+language+'.pdf';
  const content=manualNode('manual-content');content.replaceChildren();
  for(const chapter of document.chapters){
   const section=window.document.createElement('section');section.className='manual-chapter card';section.id=chapter.id;
   const heading=window.document.createElement('h2');heading.textContent=chapter.number+'. '+chapter.title;section.append(heading);
   const body=window.document.createElement('div');body.innerHTML=chapter.html; // Reviewed, locally built documentation; never API/user record text.
   for(const link of body.querySelectorAll('a[href^="https://"]')){link.target='_blank';link.rel='noopener noreferrer';}
   section.append(body);content.append(section);
  }
  const toc=manualNode('manual-toc');toc.replaceChildren();
  for(const group of document.groups){
   const title=window.document.createElement('h3');title.textContent=group.title;toc.append(title);
   for(const chapter of document.chapters.filter(chapter=>chapter.group===group.id)){
    const link=window.document.createElement('a');link.href='#'+chapter.id;link.textContent=chapter.number+'. '+chapter.title;
    link.addEventListener('click',()=>{manualNode('manual-search').value='';filterManual();if(location.hash===link.hash)showManualTarget();});toc.append(link);
   }
  }
  filterManual();requestAnimationFrame(showManualTarget);
 }catch(error){if(revision===manualRevision){manualText('manual-error','The manual is unavailable.');manualNode('manual-error').hidden=false;}}
 finally{if(revision===manualRevision)manualNode('manual-content').setAttribute('aria-busy','false');}
}
manualNode('manual-search').addEventListener('input',()=>{if(manualDocument)filterManual();});
manualNode('manual-reset').addEventListener('click',()=>{manualNode('manual-search').value='';filterManual();});
window.addEventListener('hashchange',()=>{if(manualDocument)showManualTarget();});
document.addEventListener('station-language-change',()=>loadManual());
appI18n.ready.then(loadManual);
