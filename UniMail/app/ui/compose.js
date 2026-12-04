"use strict";

Object.assign(labels,{
 smtp_utf:["学校服务器不支持此国际化邮箱地址","The server does not support this international email address","Der Server unterstützt diese internationale E-Mail-Adresse nicht"],
 write:["写邮件","Compose","Verfassen"],drafts:["草稿","Drafts","Entwürfe"],sentBox:["已发送","Sent","Gesendet"],
 reply:["回复","Reply","Antworten"],replyall:["回复全部","Reply all","Allen antworten"],forward:["转发","Forward","Weiterleiten"],
 send:["发送","Send","Senden"],bcc:["密送","Bcc","Bcc"],messageText:["正文","Message","Nachricht"],
 addfile:["添加附件","Attach files","Dateien anhängen"],removeFile:["移除附件","Remove attachment","Anhang entfernen"],
 ccMore:["抄送 / 密送","Cc / Bcc","Cc / Bcc"],listAddress:["邮件列表","Mailing list","Verteiler"],
 draft:["本地草稿","Local draft","Lokaler Entwurf"],draftSaved:["草稿已保存","Draft saved","Entwurf gespeichert"],
 saving:["正在保存","Saving","Wird gespeichert"],discard:["删除草稿","Discard draft","Entwurf löschen"],
 discardAsk:["删除这封本地草稿？","Discard this local draft?","Diesen lokalen Entwurf löschen?"],
 preparing:["正在连接发件服务器","Connecting to mail server","Verbindung zum Postausgangsserver"],
 transmitting:["正在发送","Sending","Wird gesendet"],unknown:["发送状态待确认","Delivery unconfirmed","Versandstatus unklar"],
 delivery_unknown:["发送结果不确定。请先核对学校邮箱的「已发送」。","Delivery is uncertain. Check your university Sent folder.","Versand unklar. Bitte den Gesendet-Ordner im Uni-Postfach prüfen."],
 copy_pending:["已发送 · 待同步到学校邮箱","Sent · school folder sync pending","Gesendet · Ablage im Uni-Postfach ausstehend"],
 sent:["已保存到学校邮箱的「已发送」","Saved in university Sent folder","Im Gesendet-Ordner des Uni-Postfachs gespeichert"],
 checkSent:["核对「已发送」","Check Sent folder","Gesendet-Ordner prüfen"],unlockDraft:["已核对，恢复为草稿","Checked · restore as draft","Geprüft · als Entwurf öffnen"],
 unlockAsk:["已核对学校邮箱并确认要恢复为草稿？再次发送可能产生重复邮件。","Checked your university mailbox? Sending again could duplicate the message. Restore as draft?","Uni-Postfach geprüft? Erneutes Senden kann ein Duplikat erzeugen. Als Entwurf öffnen?"],
 emptyDrafts:["没有本地草稿","No local drafts","Keine lokalen Entwürfe"],emptySent:["还没有从 UniMail 发出的邮件","No messages sent from UniMail yet","Noch keine mit UniMail gesendeten Nachrichten"],
 invalid_address:["请检查收件地址；多个地址用逗号分隔。","Check recipients. Separate addresses with commas.","Empfänger prüfen. Mehrere Adressen durch Kommas trennen."],
 smtp_auth:["发件服务器未接受登录信息","SMTP sign-in failed","SMTP-Anmeldung fehlgeschlagen"],
 smtp_network:["未能提交邮件，草稿已保留","Could not submit. Draft saved.","Übermittlung fehlgeschlagen. Entwurf gespeichert."],
 smtp_recipient:["有收件地址被拒绝，整封邮件已保留为草稿","A recipient was rejected. The entire message remains a draft.","Ein Empfänger wurde abgelehnt. Die Nachricht bleibt als Entwurf erhalten."],
 smtp_sender:["发件地址被服务器拒绝","Sender address rejected","Absenderadresse abgelehnt"],
 smtp_rejected:["服务器拒绝邮件，草稿已保留","Server rejected the message. Draft kept.","Server hat die Nachricht abgelehnt. Entwurf gespeichert."],
 sent_folder:["无法确认学校的已发送文件夹，可稍后重试同步","Could not verify the university Sent folder. Retry sync later.","Gesendet-Ordner konnte nicht bestätigt werden. Später erneut versuchen."],
 sender_mismatch:["请连接这封草稿对应的学校邮箱","Connect this draft’s university account","Das zum Entwurf gehörende Uni-Postfach verbinden"],
 draft_conflict:["草稿在另一窗口已更改，请重新打开核对","Draft changed in another window. Reopen to review.","Entwurf in einem anderen Fenster geändert. Bitte erneut öffnen."],
 draft_locked:["该邮件当前不能编辑，请重新打开","Message is no longer editable. Reopen it.","Nachricht ist nicht mehr bearbeitbar. Bitte erneut öffnen."],
 seen_failed:["学校邮箱的已读标记待同步","Read status awaiting sync","Gelesen-Status noch nicht synchronisiert"],
 recipients:["收件地址","Recipients","Empfänger"],mailSubject:["主题","Subject","Betreff"],
 syncPending:["邮箱更改待同步","Mailbox changes pending","Postfachänderungen ausstehend"]
});
let editor=null;
function draftButton(d){
 return '<button class="subject" data-out-id="'+esc(d.id)+'">'+esc(d.subject||t("noTitle"))+'</button>';
}
function outgoingList(node){
 const drafts=filter==="drafts";
 const term=search.trim().toLowerCase();
 const rows=(data.outgoing||[]).filter(d=>{
   const delivered=["copy_pending","sent"].includes(d.state);
   return delivered!==drafts&&(!term||(d.subject+" "+d.recipient).toLowerCase().includes(term));
 });
 node.innerHTML=rows.length?rows.map(d=>'<article class="mailrow"><div class="messagelead">'+icon("notice")+
   '</div><div class="mailinfo"><div class="byline"><span>'+esc(d.recipient)+'</span><time>'+esc(stamp(d.updated))+
   '</time></div>'+draftButton(d)+'<div>'+badge(t(d.state),d.state==="unknown"?"amber":"")+'</div></div></article>').join(""):
   '<div class="empty"><h2>'+t(drafts?"emptyDrafts":"emptySent")+'</h2>'+btn("write","compose-new","plain","plus")+'</div>';
}
function composeFiles(d,editable){
 return d.files.map(f=>'<div class="fileitem"><button type="button" data-out-file="'+esc(f.id)+'">'+icon("file")+esc(f.name)+'</button>'+
   (editable?'<button type="button" data-drop-file="'+esc(f.id)+'" aria-label="'+t("removeFile")+'">'+icon("close")+'</button>':"")+'</div>').join("");
}
function listHints(d){
 const recipients=["to","cc","bcc"].map(k=>($("#out-"+k)?.value||"").toLowerCase()).join(", ");
 const found=new Set(d.lists.filter(a=>recipients.includes(a.toLowerCase())));
 for(const match of recipients.matchAll(/[\w.+-]+@(?:listserv|lists|list)\.[\w.-]+/g))found.add(match[0]);
 $("#list-hint").innerHTML=Array.from(found,a=>badge(t("listAddress")+" · "+a,"amber")).join(" ");
}
function draftPayload(ed){
 const fields={};
 for(const k of ["to","cc","bcc","subject","body"])fields[k]=$("#out-"+k).value;
 return {...fields,id:ed.d.id,rev:ed.d.rev,editor:ed.client,serial:ed.serial};
}
function flushDraft(ed=editor){
 if(!ed||!ed.changed)return ed?.pending||Promise.resolve();
 clearTimeout(ed.timer);
 const snapshot=draftPayload(ed);
 ed.changed=false;
 ed.pending=(ed.pending||Promise.resolve()).catch(()=>{}).then(async()=>{
   ed.inFlight=true;
   try{
     snapshot.rev=ed.d.rev;
     const r=await api("out-save",snapshot);
     ed.d.rev=r.rev;
     if(ed===editor&&snapshot.serial===ed.serial)$("#draft-status").textContent=t("draftSaved");
   }catch(e){
     if(ed===editor){ed.changed=true;$("#draft-status").textContent=t(e.message);}
     throw e;
   }finally{ed.inFlight=false;}
 });
 return ed.pending;
}
function showOutgoing(d){
 const edit=d.state==="draft";
 const title=t(edit?"write":d.state==="unknown"?"unknown":"sentBox");
 const fields=(k,label,type="text")=>'<label>'+t(label)+'<input id="out-'+k+'" type="'+type+'" value="'+esc(d[k])+'" '+(edit?"":"readonly")+'></label>';
 const meta='<p class="byline">'+t("from")+' · '+esc(d.account||data.settings.account||t("needs_mail"))+'</p>';
 const cc='<details '+(d.cc||d.bcc?"open":"")+'><summary>'+t("ccMore")+'</summary>'+fields("cc","cc")+fields("bcc","bcc")+'</details>';
 let buttons="";
 if(edit)buttons=btn("send","compose-send","primary","arrow")+btn("discard","compose-delete","quiet");
 if(d.state==="unknown"||d.state==="copy_pending")buttons=btn("checkSent","compose-check","plain")+(d.state==="unknown"?btn("unlockDraft","compose-unlock","quiet"):"");
 const status=d.problem?t(d.problem):t(d.state);
 showPanel("out",d.id,title,'<div class="sheet composer"><h2>'+title+'</h2>'+meta+fields("to","recipients")+cc+
   '<div id="list-hint"></div>'+fields("subject","mailSubject")+'<label>'+t("messageText")+
   '<textarea id="out-body" rows="10" '+(edit?"":"readonly")+'>'+esc(d.body)+'</textarea></label><div id="out-files" class="attachmentlist">'+composeFiles(d,edit)+'</div>'+
   (edit?btn("addfile","compose-file","plain small","attach")+'<input type="file" id="out-upload" hidden multiple>':"")+
   '<p id="draft-status" class="draftstatus" role="status">'+esc(status)+'</p><div class="actions">'+buttons+'</div></div>');
 editor={d,client:crypto.randomUUID(),serial:0,changed:false,pending:null,timer:null,uploads:0,sending:false};
 listHints(d);
 if(edit)(d.to?$("#out-body"):$("#out-to")).focus();
}
async function composeAction(act){
 if(act==="compose-new"||["reply","replyall","forward"].includes(act)){
   const d=await api("out-new",{mode:act==="compose-new"?"new":act,source:dialog?.id});
   showOutgoing(d);return;
 }
 const ed=editor;if(!ed)return;
 const id=ed.d.id;
 if(act==="compose-file"){$("#out-upload").click();return;}
 if(ed.uploads||ed.sending)throw Error("busy");
 if(act==="compose-send"){
   ed.sending=true;
   const box=content.querySelector(".composer");box.inert=true;
   try{
     await flushDraft(ed);
     $("#draft-status").textContent=t("transmitting");
     await api("out-send",{id,rev:ed.d.rev});
     closePanel();view="notice";filter="sentBox";await refresh(true);toast(t("copy_pending"));
   }catch(e){
     const latest=await api("out-detail",{id});
     if(ed===editor&&e.message!=="draft_conflict")showOutgoing(latest);
     throw e;
   }finally{box.inert=false;ed.sending=false;}
 }else if(act==="compose-delete"&&window.confirm(t("discardAsk"))){
   await flushDraft(ed);await api("out-discard",{id});closePanel();await refresh(true);
 }else if(act==="compose-check"){
   await api("out-check",{id});showOutgoing(await api("out-detail",{id}));await refresh(true);
 }else if(act==="compose-unlock"&&window.confirm(t("unlockAsk"))){
   await api("out-unlock",{id});showOutgoing(await api("out-detail",{id}));await refresh(true);
 }
}
document.addEventListener("input",e=>{
 if(!editor||dialog?.kind!=="out"||!["out-to","out-cc","out-bcc","out-subject","out-body"].includes(e.target.id))return;
 editor.serial++;editor.changed=true;
 $("#draft-status").textContent=t("saving");
 listHints(editor.d);
 clearTimeout(editor.timer);
 editor.timer=setTimeout(guard(()=>flushDraft()),180);
});
document.addEventListener("change",async e=>{
 if(e.target.id!=="out-upload")return;
 const ed=editor;ed.uploads++;
 try{
   for(const f of e.target.files){
     const r=await fetch("/api/out-file",{method:"POST",headers:{"X-UniMail":token,"X-Draft":ed.d.id,"X-Filename":encodeURIComponent(f.name)},body:f});
     if(!r.ok)throw Error((await r.json()).error);
   }
 }catch(err){toast(t(err.message));}
 finally{
   ed.uploads--;
   if(ed===editor){ed.d.files=(await api("out-detail",{id:ed.d.id})).files;$("#out-files").innerHTML=composeFiles(ed.d,true);e.target.value="";}
 }
});
function keepDraftOnClose(){
 const ed=editor;
 if(!ed||!ed.changed&&!ed.pending||ed.d.state!=="draft"||dialog?.kind!=="out")return;
 const body=JSON.stringify(draftPayload(ed));
 if(new Blob([body]).size<60000)
   fetch("/api/out-save",{method:"POST",keepalive:true,headers:{"X-UniMail":token,"Content-Type":"application/json"},body}).catch(()=>{});
}
window.addEventListener("pagehide",keepDraftOnClose);
window.addEventListener("beforeunload",e=>{
 if(!editor||dialog?.kind!=="out")return;
 if(editor.uploads||((editor.changed||editor.inFlight)&&new Blob([JSON.stringify(draftPayload(editor))]).size>=60000)){
   flushDraft().catch(()=>{});e.preventDefault();e.returnValue="";
 }
});
document.addEventListener("visibilitychange",()=>{
 if(document.visibilityState==="hidden"&&dialog?.kind==="out"&&editor?.changed)flushDraft().catch(()=>{});
});
