"use strict";
const $=s=>document.querySelector(s);
const main=$("#main"), rail=$("#rail"), panel=$("#panel"), content=$("#panelcontent");
const token=location.hash.slice(1)||sessionStorage.getItem("session")||"";
const windowId=crypto.randomUUID();
const desktop=Number(new URLSearchParams(location.search).get("desktop"));
if(token)document.title="UniMail Calendar ["+location.port+"]";
if(token){sessionStorage.setItem("session",token);history.replaceState(null,"",location.pathname+location.search);}
let data={mail:[],events:[],history:[],settings:{},worker:{}};
let lang="zh", view="calendar", mode="week", filter="notices", search="", dialog=null, toastTimer, closed=false;
let anchor=berlinDay(),mini=day(anchor), focusId="", lastWorker="", wasBusy=false;
const locales={en:"en-GB",de:"de-DE",zh:"zh-CN"};
function t(k){return (labels[k]||labels.internal_error)[{zh:0,en:1,de:2}[lang]];}
function esc(v){return String(v??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));}
function day(s){return new Date(typeof s==="string"?s.slice(0,10)+"T12:00:00":s);}
function iso(d){return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-");}
function berlinDay(){return new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Berlin",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());}
function offset(d,n){let x=day(d);x.setDate(x.getDate()+n);return x;}
function monday(d){return offset(d,-((day(d).getDay()+6)%7));}
function fmt(d,opts){return day(d).toLocaleDateString(locales[lang],opts);}
function dateTime(v){if(!v)return "";return fmt(v,{year:"numeric",month:"short",day:"numeric"})+(v.length>10?" · "+v.slice(11,16):"");}
function stamp(v){return v?fmt(v,{month:"short",day:"numeric"})+(v.length>10?" "+v.slice(11,16):""):"";}
function clock(v){return v?.length>10?v.slice(11,16):"";}
function range(a,b){return dateTime(a)+(b?" – "+(a.slice(0,10)===b.slice(0,10)?clock(b):dateTime(b)):"");}
const paths={calendar:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v5m10-5v5M3 11h18"/>',
 pending:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',notice:'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/>',
 settings:'<path d="M4 6h7m4 0h5M4 12h2m4 0h10M4 18h10m4 0h2"/><circle cx="13" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
 prev:'<path d="m14 6-6 6 6 6"/>',next:'<path d="m10 6 6 6-6 6"/>',close:'<path d="m6 6 12 12M18 6 6 18"/>',plus:'<path d="M12 5v14M5 12h14"/>',
 attach:'<path d="m9 15 7-7a2 2 0 0 1 3 3l-9 9a4 4 0 0 1-6-6l10-10a3 3 0 0 1 5 5l-9 9"/>',
 sync:'<path d="M20 6v5h-5M4 18v-5h5"/><path d="M5 9a7 7 0 0 1 12-4l3 5M4 14l3 5a7 7 0 0 0 12-4"/>',exit:'<path d="M10 4H5v16h5m5-12 4 4-4 4m-6-4h10"/>',loc:'<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2"/>',
 search:'<circle cx="10" cy="10" r="6.5"/><path d="m15 15 5 5"/>',check:'<path d="m4 12 5 5L20 6"/>',file:'<path d="M6 3h8l4 4v14H6zM14 3v5h4"/>',
 arrow:'<path d="M4 12h15m-5-5 5 5-5 5"/>',more:'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'};
function icon(k){return '<svg class="ic" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+(paths[k]||"")+'</svg>';}
function btn(k,action,style="",ico=""){return '<button type="button" class="'+style+'" data-act="'+action+'">'+(ico?icon(ico):"")+t(k)+'</button>';}
function ib(k,action,ico=k){return '<button type="button" class="iconbtn" data-act="'+action+'" aria-label="'+esc(t(k))+'" title="'+esc(t(k))+'">'+icon(ico)+'</button>';}
function toast(msg){const el=$("#toast");el.textContent=msg;el.classList.add("on");clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.classList.remove("on"),4000);}
async function api(path,body={},binary=false){
 const r=await fetch("/api/"+path,{method:"POST",headers:{"X-UniMail":token,"Content-Type":body instanceof File?"application/zip":"application/json"},body:body instanceof File?body:JSON.stringify(body)});
 if(!r.ok){let msg=await r.json().catch(()=>({}));throw Error(msg.error||"offlineSession");}
 return binary?r.blob():r.json();
}
function guard(fn){return async (...args)=>{try{return await fn(...args);}catch(e){toast(t(e.message));}};}
function monthShift(d,n){const dt=day(d);dt.setDate(1);dt.setMonth(dt.getMonth()+n);return dt;}
function gridDays(d){let first=day(d);first.setDate(1);let begin=monday(first);return Array.from({length:42},(_,i)=>offset(begin,i));}
function navDate(value){anchor=iso(day(value));mini=day(anchor);render();}
function miniMonth(){
 const days=gridDays(mini),m=mini.getMonth(),week=iso(monday(anchor)),last=iso(offset(monday(anchor),6)),today=berlinDay();
 return '<div class="mini"><div class="minihead"><strong>'+fmt(mini,{month:"long",year:"numeric"})+'</strong><span>'+ib("prev","mini-prev")+ib("next","mini-next")+'</span></div><div class="tinygrid">'+days.slice(0,7).map(d=>'<small>'+fmt(d,{weekday:"narrow"})+'</small>').join("")+days.map(d=>{let v=iso(d);return '<button class="'+(v===today?"today ":"")+(m!==d.getMonth()?"outside ":"")+(v>=week&&v<=last?"inweek ":"")+(v===anchor?"marked":"")+'" title="'+esc(dateTime(v))+'" data-date="'+v+'">'+d.getDate()+'</button>';}).join("")+'</div></div>';
}
function navButton(key,count=0){
 const label=count?t(key==="notice"?"unreadCount":"proposalCount").replace("{n}",String(count)):t(key);
 const badge=count?'<span class="nav-count" aria-hidden="true">'+(count>99?"99+":count)+'</span>':"";
 const active=view===key;
 return '<button class="nav '+(active?"active":"")+'" data-nav="'+key+'" aria-label="'+esc(label)+'" title="'+esc(label)+'"'+(active?' aria-current="page"':'')+'>'+icon(key)+'<span class="nav-label">'+t(key)+'</span>'+badge+'</button>';
}
function renderRail(){
 const p=data.settings,w=data.worker;
 const pending=data.mail.filter(m=>m.state==="pending").length;
 const unread=data.mail.filter(m=>m.unread&&isNotice(m)).length;
 rail.innerHTML='<div class="brand"><img src="/icon.svg" width="38" height="38" alt=""><b>UniMail</b></div>'+btn("write","compose-new","primary compose-rail","plus")+'<nav>'+navButton("calendar")+navButton("pending",pending)+navButton("notice",unread)+'</nav>'+miniMonth()+'<div class="railfoot">'+navButton("settings")+'<div class="connection"><i class="'+(w.error?"warn":p.last_sync?"online":"")+'"></i><div><strong>'+esc(w.busy?t(w.phase==="analyzing"?"analyzing":"syncing"):p.account?p.account.split("@")[0]:t("offline"))+'</strong><small>'+esc(w.error?t(w.error):data.writeError?t("syncPending"):p.last_sync?t("last")+" "+stamp(p.last_sync):p.account?t("unsynced"):"Uni Stuttgart")+'</small></div>'+ib("sync","sync","sync")+'</div></div>';
}
function render(){
 rememberMailboxPosition();
 if(main.querySelector("#list")&&view!=="notice"&&view!=="pending")main.scrollTop=0;
 document.documentElement.lang=locales[lang];$("#skip").textContent=t("skip");renderRail();
 if(view==="calendar") calendar(); else if(view==="settings") settings(); else mailbox();
}
async function refresh(force=false){
 if(!force){
   const brief=await api("status");
   if(brief.revision===data.revision&&(!data.pendingUntil||brief.minute<=data.pendingUntil)){
     const w=brief.worker,changed=JSON.stringify(w)!==JSON.stringify(data.worker)||brief.writeError!==data.writeError;
     data.writeError=brief.writeError;data.push=brief.push;
     data.worker=w;
     if(changed)renderRail();
     if(wasBusy&&!w.busy&&(w.error||w.message))toast(t(w.error||w.message));
     wasBusy=w.busy;
     return;
   }
 }
 const next=await api("state");if(next.revision<data.revision)return;
 const changed=JSON.stringify(next.mail)!==JSON.stringify(data.mail)||JSON.stringify(next.events)!==JSON.stringify(data.events)||JSON.stringify(next.history)!==JSON.stringify(data.history);
 const outChanged=JSON.stringify(next.outgoing)!==JSON.stringify(data.outgoing);
 const oldLang=lang;data=next;lang=next.settings.language;
 if(force||oldLang!==lang||((changed||outChanged)&&view!=="settings"))render();else renderRail();
 const w=next.worker;if(wasBusy&&!w.busy&&(w.error||w.message))toast(t(w.error||w.message));wasBusy=w.busy;
}
function closePanel(){panel.close();dialog=null;}
async function saveSettings(){let form=$("#settingsform");if(!form.reportValidity())return false;
 await api("settings",{account:$("#account").value,password:$("#password").value,key:$("#key").value,days:$("#days").value,language:$("#lang").value});return true;}
async function downloadFile(endpoint,d,name){
 const blob=await api(endpoint,d,true),url=URL.createObjectURL(blob),a=document.createElement("a");
 a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
}
async function handleClick(e){
 const b=e.target.closest("button");if(!b)return;
 if(b.dataset.outId){showOutgoing(await api("out-detail",{id:b.dataset.outId}));return;}
 if(b.dataset.outFile&&editor){
   const f=editor.d.files.find(x=>x.id===b.dataset.outFile);
   await downloadFile("out-file-download",{id:editor.d.id,file:f.id},f.name);return;
 }
 if(b.dataset.dropFile&&editor){
   await api("out-remove-file",{id:editor.d.id,file:b.dataset.dropFile});
   editor.d.files=editor.d.files.filter(x=>x.id!==b.dataset.dropFile);
   $("#out-files").innerHTML=composeFiles(editor.d,true);return;
 }
 if(b.dataset.nav){view=b.dataset.nav;render();return;}
 if(b.dataset.date||b.dataset.dayweek){view="calendar";mode="week";navDate(b.dataset.date||b.dataset.dayweek);return;}
 if(b.dataset.mail){await viewMail(b.dataset.mail);return;}
 if(b.dataset.event){viewEvent(b.dataset.event);return;}
 if(b.dataset.history){viewHistory(b.dataset.history);return;}
 if(b.dataset.filter){filter=b.dataset.filter;render();return;}
 if(b.dataset.attach!==undefined){await downloadFile("attachment",{id:Number(b.dataset.id),index:Number(b.dataset.attach)},b.textContent.trim());return;}
 const act=b.dataset.act;if(!act)return;
 if(act.startsWith("compose-")||["reply","replyall","forward"].includes(act)){await composeAction(act);return;}
 switch(act){
 case "mini-prev":case "mini-next":mini=monthShift(mini,act==="mini-next"?1:-1);renderRail();break;
 case "prev":case "next":{const n=act==="next"?1:-1;navDate(mode==="week"?offset(anchor,7*n):monthShift(anchor,n));break;}
 case "today":navDate(berlinDay());break;
 case "week":case "month":mode=act;render();break;
 case "new":eventForm();break;
 case "edit":eventForm(data.events.find(x=>x.id===dialog.id));break;
 case "close":if(dialog?.kind==="out"){if(editor.uploads||editor.sending)throw Error("busy");await flushDraft();}closePanel();break;
 case "settings":view="settings";render();break;
 case "delete-event":if(window.confirm(t("deleteAsk"))){await api("delete",{id:dialog.id});closePanel();await refresh(true);}break;
 case "add":case "dismiss":{const row=b.closest("[data-row]"),id=Number(row.dataset.row),m=data.mail.find(x=>x.id===id),start=row.querySelector("select")?.value||m.facts.options[0];await api("decision",{id,action:act,start});if(panel.open)closePanel();await refresh(true);toast(t(act==="add"?"added":"skipped"));break;}
 case "retry":await api("retry",{id:dialog.id});wasBusy=true;closePanel();await refresh();break;
 case "sync":await api("sync");wasBusy=true;await refresh();break;
 case "save-settings":if(await saveSettings()){await refresh(true);toast(t("saved"));}break;
 case "testmail":case "testai":if(await saveSettings()){await api(act);wasBusy=true;await refresh(true);}break;
 case "backup":await downloadFile("backup",{},"UniMail-"+berlinDay()+".zip");break;
 case "restore":$("#backupfile").click();break;
 case "original":await downloadFile("original",{id:dialog.id},"original.eml");break;
 case "quit":await api("quit");closed=true;$("#shell").innerHTML='<div class="empty"><h2>'+t("quitDone")+'</h2></div>';window.close();break;
 }
}
document.addEventListener("click",guard(handleClick));
document.addEventListener("dblclick",e=>{let col=e.target.closest("[data-slotday]");if(!col||e.target.closest("button"))return;let rect=col.getBoundingClientRect(),minutes=Math.min(1439,Math.floor((Number(col.dataset.low)*60+(e.clientY-rect.top)/rect.height*Number(col.dataset.hours)*60)/15)*15);eventForm({},col.dataset.slotday+"T"+String(Math.floor(minutes/60)).padStart(2,"0")+":"+String(minutes%60).padStart(2,"0"));});
document.addEventListener("input",e=>{
 if(e.target.id!=="search")return;
 search=e.target.value;
 mailboxSearch[view]=search;
 drawList();
 main.scrollTop=0;
});
document.addEventListener("change",guard(async e=>{
 if(e.target.id==="lang"){await api("settings",{language:e.target.value});const vals=["account","password","key","days"].map(k=>[k,$("#"+k).value]);await refresh(true);for(const [k,v] of vals)$("#"+k).value=v;}
 if(e.target.id==="allday"){for(const k of ["estart","eend"]){const el=$("#"+k),v=el.value,on=e.target.checked;el.type=on?"date":"datetime-local";el.value=!v?"":on?v.slice(0,10):v.slice(0,10)+"T09:00";}}
 if(e.target.id==="backupfile"&&e.target.files.length){if(window.confirm(t("restoreAsk"))){await api("restore",e.target.files[0]);await refresh(true);toast(t("restored"));}else e.target.value="";}
}));
document.addEventListener("submit",guard(async e=>{
 e.preventDefault();if(e.target.id==="settingsform"){if(await saveSettings()){await refresh(true);toast(t("saved"));}return;}
 if(e.target.id!=="eventform")return;
 let start=$("#estart").value;await api("event",{id:dialog.id,title:$("#etitle").value,start,end:$("#eend").value,location:$("#eloc").value,notes:$("#enotes").value});closePanel();view="calendar";anchor=start.slice(0,10);mini=day(anchor);await refresh(true);toast(t("saved"));
}));
const dismissPanel=guard(async()=>{
 if(dialog?.kind==="out"){if(editor.uploads||editor.sending)throw Error("busy");await flushDraft();}
 closePanel();
});
panel.addEventListener("cancel",e=>{e.preventDefault();dismissPanel();});
panel.addEventListener("click",e=>{if(e.target===panel)dismissPanel();});
panel.addEventListener("close",()=>{if(!panel.open){dialog=null;editor=null;}});
async function openNotification(target){
 if(dialog?.kind==="out"){
   if(editor.uploads||editor.sending)throw Error("busy");
   await flushDraft();
 }
 if(panel.open)closePanel();
 view="notice";filter="all";
 await refresh(true);
 if(Number(target)>0)await viewMail(Number(target));
}
async function pulse(){
 while(!closed){
   let status;
   try{status=await api("pulse",{window:windowId,desktop});}catch{break;}
   if(closed)break;
   if(status.quitting){closed=true;$("#shell").textContent=t("quitDone");window.close();break;}
   if(status.activate){
     window.focus();
     if(status.mail!=null)await guard(openNotification)(status.mail);
   }
 }
}
async function boot(){
 if(!token){main.textContent=t("reenter");return;}
 await refresh(true);
 const target=new URLSearchParams(location.search).get("mail");
 if(target!==null){
   await openNotification(target);
   history.replaceState(null,"",location.pathname);
 }
 pulse();
 const poll=async()=>{if(closed)return;try{await refresh();}catch{if(!closed)toast(t("offlineSession"));return;}setTimeout(poll,data.worker.busy?900:3500);};setTimeout(poll,1200);
}
guard(boot)();
window.addEventListener("pagehide",()=>{
 if(closed||!token)return;
 closed=true;
 fetch("/api/window-closed",{method:"POST",keepalive:true,headers:{"X-UniMail":token,"Content-Type":"application/json"},body:JSON.stringify({window:windowId,desktop})}).catch(()=>{});
});
