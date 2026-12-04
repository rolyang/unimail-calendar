"use strict";

// Keep reading positions in this window. IDs survive new arrivals and reordering.
const readingPositions=new Map();
const mailboxSearch={notice:"",pending:""};

function rememberMailboxPosition(){
 const list=main.querySelector("#list");
 if(!list)return;

 const position={search:$("#search").value,scrollTop:main.scrollTop,offset:0,candidates:[]};
 readingPositions.set(list.dataset.positionKey,position);
 if(!position.scrollTop)return;

 const top=main.getBoundingClientRect().top;
 const items=Array.from(list.querySelectorAll(".subject"));
 const index=items.findIndex(item=>item.closest(".mailrow").getBoundingClientRect().bottom>top);
 if(index<0)return;
 position.offset=items[index].closest(".mailrow").getBoundingClientRect().top-top;
 // If the first visible message leaves this list, continue with its neighbour.
 for(const item of [items[index],items[index+1],items[index-1]]){
   if(item)position.candidates.push(item.dataset.mail||item.dataset.outId);
 }
}

function restoreMailboxPosition(list){
 const position=readingPositions.get(list.dataset.positionKey);
 if(!position||position.search!==search){
   main.scrollTop=0;
   return;
 }
 for(const id of position.candidates){
   const key=CSS.escape(id);
   const item=list.querySelector('[data-mail="'+key+'"],[data-out-id="'+key+'"]');
   if(!item)continue;
   const rect=item.closest(".mailrow").getBoundingClientRect();
   const offset=Math.max(position.offset,1-rect.height);
   main.scrollTop+=rect.top-main.getBoundingClientRect().top-offset;
   return;
 }
 main.scrollTop=position.scrollTop;
}

function badge(text,style=""){return '<span class="badge '+style+'">'+esc(text)+'</span>';}
function mailTags(m){let f=m.facts,a=[];
 if(f.deadline)a.push(badge(t("deadline")+" "+stamp(f.deadline),"amber"));if(f.expiry)a.push(badge(t("expiry")+" "+stamp(f.expiry)));
 if(m.state==="calendar")a.push(badge(t("added"),"blue"));if(m.decision==="dismiss")a.push(badge(t("skipped")));
 if(m.decision==="removed")a.push(badge(t("removed")));
 if(m.error==="moved"){
   const h=data.history.find(x=>x.mail_id===m.id&&x.reason==="move");
   a.push(badge(t("moved")+(h?" · "+stamp(h.start)+" → "+stamp(h.replacement):""),"blue"));
 }else if(m.error)a.push(badge(t(m.error),"amber"));else if(m.state==="queued")a.push(badge(t("queued")));
 return a.join("");}
function mailbox(){
 const pending=view==="pending";
 search=mailboxSearch[view];
 main.innerHTML='<header class="pagehead"><div class="headingpair"><h1>'+t(view)+'</h1></div>'+btn("sync","sync","plain","sync")+'</header><div class="mailtools">'+(!pending?'<div class="tabs">'+["notices","deadlines","all","drafts","sentBox"].map(f=>'<button data-filter="'+f+'" class="'+(filter===f?"active":"")+'">'+t(f)+'</button>').join("")+'</div>':"")+'<label class="search">'+icon("search")+'<input id="search" value="'+esc(search)+'" placeholder="'+t("search")+'" aria-label="'+t("search")+'"></label></div><div id="list"></div>';
 const list=$("#list");
 list.dataset.positionKey=pending?"pending":filter;
 drawList();
 restoreMailboxPosition(list);
}
function actionRow(m){let opts=m.facts.options||[];
 if(!opts.length||m.state==="calendar"||m.facts.kind==="cancel")return "";
 let pending=m.state==="pending";
 return '<div class="actions" data-row="'+m.id+'">'+(opts.length>1?'<select aria-label="'+t("choose")+'">'+opts.map(x=>'<option value="'+esc(x)+'">'+esc(dateTime(x))+'</option>').join("")+'</select>':"")+btn(pending?"confirm":"add","add",pending?"primary small":"plain small",pending?"check":"plus")+(pending?btn("dismiss","dismiss","quiet small"):"")+'</div>';
}
function isNotice(m){
 return (m.state!=="calendar"&&m.state!=="pending")||m.error==="moved";
}

function subjectButton(m){
 const unread=m.unread?' aria-description="'+esc(t("unread"))+'"':"";
 const dot=m.unread?'<span class="unread-dot" aria-hidden="true"></span>':"";
 return '<button class="subject" data-mail="'+m.id+'"'+unread+'>'+dot+esc(m.subject||t("noTitle"))+(m.attached?icon("attach"):"")+'</button>';
}

function drawList(){
 if(view!=="pending"&&["drafts","sentBox"].includes(filter)){outgoingList($("#list"));return;}
 const term=search.trim().toLowerCase(),pending=view==="pending";
 const ms=data.mail.filter(m=>(pending?m.state==="pending":filter==="all"|| (filter==="deadlines"?!!m.facts.deadline:isNotice(m)))&&(!term||(m.subject+" "+m.sender).toLowerCase().includes(term)));
 const node=$("#list");if(!node)return;
 if(!ms.length){node.innerHTML='<div class="empty"><div class="emptyicon">'+icon(pending?"pending":"notice")+'</div><h2>'+t(term?"emptySearch":pending?"emptyPending":"emptyMail")+'</h2><p>'+(!term?t(pending?"pendingHelp":"mailHelp"):"")+'</p>'+(!data.settings.account&&!term?btn("connect","settings","plain"):"")+'</div>';return;}
 node.innerHTML=ms.map(m=>'<article class="mailrow"><div class="messagelead">'+icon(pending?"pending":"notice")+'</div><div class="mailinfo"><div class="byline"><span>'+esc(m.sender.replace(/<[^>]+>/g,"").trim()||m.sender)+'</span><time>'+esc(stamp(m.received))+'</time></div>'+subjectButton(m)+(m.facts.options?.length?'<div class="factline">'+icon("calendar")+esc(m.facts.options.map(x=>stamp(x)).join(" / "))+(m.facts.location?" · "+esc(m.facts.location):"")+'</div>':"")+(pending&&m.facts.quote?'<blockquote>'+esc(m.facts.quote)+'</blockquote>':"")+'<div class="badges">'+mailTags(m)+'</div>'+actionRow(m)+'</div></article>').join("");
}
