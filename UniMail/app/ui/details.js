"use strict";

function showPanel(kind,id,title,body){
 dialog={kind,id};content.innerHTML='<div class="paneltop"><span>'+esc(title)+'</span>'+ib("close","close")+'</div>'+body;
 if(!panel.open)panel.showModal();
}
function viewEvent(id){
 let e=data.events.find(x=>x.id===id);if(!e)return;focusId=id;
 let history=data.history.filter(h=>h.event_id===id);
 showPanel("event",id,t("event"),'<div class="sheet"><span class="sheeticon">'+icon("calendar")+'</span><h2>'+esc(e.title||t("noTitle"))+'</h2><p class="keyfact">'+icon("pending")+esc(range(e.start,e.end))+'</p>'+(e.location?'<p class="keyfact">'+icon("loc")+esc(e.location)+'</p>':"")+(e.notes?'<p class="plaintext">'+esc(e.notes)+'</p>':"")+(history.length?'<h3>'+t("old")+'</h3>'+history.map(h=>'<div class="historyline"><s>'+esc(dateTime(h.start))+'</s> → '+esc(dateTime(h.replacement)||t("cancelled"))+'</div>').join(""):"")+'<div class="actions">'+btn("edit","edit","primary")+(e.mail_id?'<button class="plain" data-mail="'+e.mail_id+'">'+t("viewMail")+'</button>':"")+'</div>'+btn("deleteBtn","delete-event","danger")+'</div>');
}
function viewHistory(id){
 let h=data.history.find(x=>x.id===Number(id));if(!h)return;
 showPanel("history",id,t("old"),'<div class="sheet"><h2>'+esc(h.title)+'</h2><p><s>'+esc(range(h.start,h.end))+'</s></p><p>'+esc(h.replacement?t("move")+" "+dateTime(h.replacement):t("cancelled"))+'</p><div class="actions">'+(data.events.some(e=>e.id===h.event_id)?'<button class="primary" data-event="'+esc(h.event_id)+'">'+t("current")+'</button>':"")+(h.mail_id?'<button class="plain" data-mail="'+h.mail_id+'">'+t("viewMail")+'</button>':"")+'</div></div>');
}
function eventForm(e={},when=""){
 const start=e.start||when||anchor+"T09:00",all=start.length===10,type=all?"date":"datetime-local";
 showPanel("form",e.id||"",t(e.id?"edit":"newEvent"),'<form id="eventform" class="sheet"><h2>'+t(e.id?"edit":"newEvent")+'</h2><label>'+t("title")+'<input id="etitle" required maxlength="2000" value="'+esc(e.title||"")+'"></label><label class="checkbox"><input id="allday" type="checkbox" '+(all?"checked":"")+'>'+t("allDayCheck")+'</label><label>'+t("start")+'<input type="'+type+'" id="estart" required value="'+esc(start)+'"></label><label>'+t("end")+'<input type="'+type+'" id="eend" value="'+esc(e.end||"")+'"></label><label>'+t("where")+'<input id="eloc" value="'+esc(e.location||"")+'"></label><label>'+t("notes")+'<textarea id="enotes" rows="3">'+esc(e.notes||"")+'</textarea></label><div class="actions"><button type="submit" class="primary">'+t("save")+'</button>'+btn("cancelBtn","close","plain")+'</div></form>');
 $("#etitle").focus();
}
async function viewMail(id){
 const m=data.mail.find(x=>x.id===Number(id));if(!m)return;
 const info=await api("detail",{id:m.id});
 const line=(k,v)=>v?'<dt>'+t(k)+'</dt><dd>'+esc(v)+'</dd>':"";
 const cal=info.calendar.map(c=>'<div class="invitecard"><b>'+icon("calendar")+esc(c.title||m.subject)+'</b><p>'+esc(range(c.start,c.end))+'</p>'+(c.location?'<p>'+esc(c.location)+'</p>':"")+'</div>').join("");
 showPanel("mail",m.id,t("original"),'<div class="sheet mailsheet"><h2>'+esc(m.subject||t("noTitle"))+'</h2><dl>'+line("from",info.sender)+line("to",info.to)+line("cc",info.cc)+line("received",dateTime(info.received))+'</dl><div class="actions">'+["reply","replyall","forward"].map(k=>btn(k,k,"plain small")).join("")+'</div><div class="badges">'+mailTags(m)+'</div>'+cal+actionRow(m)+(m.state==="error"?btn("retry","retry","plain small","sync"):"")+'<div class="originalbody">'+(info.html||'<div class="plaintext">'+esc(info.body||(cal?"":t("noText")))+'</div>')+'</div>'+(info.attachments.length?'<h3>'+t("attachments")+'</h3><div class="attachmentlist">'+info.attachments.map((a,i)=>'<button data-attach="'+i+'" data-id="'+m.id+'">'+icon("file")+esc(a.name)+'</button>').join("")+'</div>':"")+'<details><summary>'+t("moreHeaders")+'</summary><pre>'+esc(info.headers.map(([k,v])=>k+": "+v).join("\n"))+'</pre></details>'+btn("download","original","plain small")+'</div>');
 await api("opened",{id:m.id});
 if(m.unread)await refresh();
}
