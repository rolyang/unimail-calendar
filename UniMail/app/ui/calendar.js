"use strict";

function weekRange(){let a=monday(anchor),b=offset(a,6);return fmt(a,{day:"numeric",month:"short"})+" – "+fmt(b,{day:"numeric",month:"short"});}
function calendar(){
 let dt=day(anchor),head=fmt(dt,{year:"numeric",month:"long"});
 main.innerHTML='<header class="pagehead"><div class="headingpair"><span class="sectionlabel">'+t("calendar")+'</span><h1>'+head+'</h1></div>'+btn("newEvent","new","primary","plus")+'</header><div class="toolbar"><div class="navtools">'+btn("today","today","plain")+'<div class="pair">'+ib("prev","prev")+ib("next","next")+'</div><span class="weekrange">'+(mode==="week"?weekRange():"")+'</span></div><div class="seg">'+["week","month"].map(k=>btn(k,k,mode===k?"selected":"")).join("")+'</div></div><section id="calendarview"></section>';
 if(!data.settings.account&&!data.mail.length&&!data.events.length){
   const setup=document.createElement("div");
   setup.className="setupnote";
   setup.innerHTML='<span>'+icon("notice")+t("firstEvent")+'</span>'+btn("connect","settings","plain small","arrow");
   $("#calendarview").before(setup);
 }
 if(mode==="week") weekView();else monthView();
}
function allEntries(){return [...data.events.map(x=>({...x,old:false})),...data.history.map(x=>({...x,old:true}))];}
function eventAttr(e){return e.old?'data-history="'+e.id+'"':'data-event="'+esc(e.id)+'"';}
function timeMinutes(v){return Number(v.slice(11,13))*60+Number(v.slice(14,16));}
function entriesOn(e,v){
 if(e.start.slice(0,10)===v)return true;
 return e.start.slice(0,10)<v&&e.end&&e.end>(v.length===10&&e.start.length>10?v+"T00:00":v);
}
function weekView(){
 let days=Array.from({length:7},(_,i)=>offset(monday(anchor),i)),today=berlinDay(),entries=allEntries();
 const groups=days.map(d=>entries.filter(e=>entriesOn(e,iso(d))));
 let low=8,high=19;
 for(let i=0;i<7;i++)for(const e of groups[i]){
   if(e.start.length<=10)continue;
   const v=iso(days[i]);const begin=e.start.startsWith(v)?timeMinutes(e.start):0;
   const finish=e.end?(e.end.startsWith(v)?timeMinutes(e.end):1440):begin+30;
   low=Math.min(low,Math.floor(begin/60));high=Math.min(24,Math.max(high,Math.ceil((finish+10)/60)));
 }
 const hours=high-low,r=document.querySelector("#calendarview");r.className="weekbox";
 let header='<div class="weekhead"><span class="timezone">Berlin</span>'+days.map(d=>'<div class="dayhead '+(iso(d)===today?"istoday":"")+'"><small>'+fmt(d,{weekday:"short"})+'</small><b>'+d.getDate()+'</b></div>').join("")+'</div>';
 const allDay=groups.some(g=>g.some(e=>e.start.length===10));
 if(allDay)header+='<div class="alldayrow"><small>'+t("allDay")+'</small>'+groups.map(g=>'<div>'+g.filter(e=>e.start.length===10).map(e=>'<button '+eventAttr(e)+' class="monthitem '+(e.old?"old":"")+'">'+esc(e.title)+'</button>').join("")+'</div>').join("")+'</div>';
 let axis='<div class="axis">'+Array.from({length:hours},(_,i)=>'<small style="top:'+(i*100/hours)+'%">'+String(i+low).padStart(2,"0")+':00</small>').join("")+'</div>';
 let cols=groups.map((gr,i)=>{
  const v=iso(days[i]);let es=gr.filter(e=>e.start.length>10).map(e=>{
   const begin=e.start.startsWith(v)?timeMinutes(e.start):0;
   const stop=e.end?(e.end.startsWith(v)?timeMinutes(e.end):1440):begin+30;
   return {e,begin,stop:Math.min(1440,Math.max(stop,begin+45)),lane:0,lanes:1};
  }).sort((a,b)=>a.begin-b.begin);
  let group=[],slots=[],boundary=-1;
  function flush(){for(const item of group)item.lanes=slots.length;group=[];slots=[];}
  for(const item of es){if(item.begin>=boundary){flush();boundary=-1;}let lane=slots.findIndex(end=>end<=item.begin);if(lane<0)lane=slots.length;slots[lane]=item.stop;item.lane=lane;group.push(item);boundary=Math.max(boundary,item.stop);}flush();
  let events=es.map(({e,begin,stop,lane,lanes})=>{
   const sub=e.old?(e.replacement?t("move")+" "+stamp(e.replacement):t("cancelled")):e.location;
   let time=clock(e.start)+(e.end?"–"+clock(e.end):"");
   return '<button '+eventAttr(e)+' class="eventchip '+(e.old?"old":e.mail_id?"linked":"personal")+'" style="top:'+((begin-low*60)/(hours*60)*100)+'%;height:calc('+((stop-begin)/(hours*60)*100)+'% - 3px);left:calc('+(lane*100/lanes)+'% + 3px);width:calc('+(100/lanes)+'% - 6px)" title="'+esc(range(e.start,e.end)+" · "+e.title+(sub?" · "+sub:""))+'"><span>'+esc(time)+'</span><strong>'+esc(e.title)+'</strong>'+(sub?'<small>'+esc(sub)+'</small>':"")+'</button>';}).join("");
  return '<div class="daycolumn '+(v===today?"istoday ":"")+(i>=5?"weekend":"")+'" data-slotday="'+v+'" data-low="'+low+'" data-hours="'+hours+'">'+events+'</div>';}).join("");
 r.innerHTML=header+'<div class="timescroll"><div class="timegrid" style="--hours:'+hours+'">'+axis+cols+'</div></div>';
 const scroller=r.querySelector(".timescroll"),head=r.querySelector(".weekhead");
 function alignHeader(){head.style.paddingRight=(scroller.offsetWidth-scroller.clientWidth)+"px";}
 alignHeader();
 if(window.calendarObserver)window.calendarObserver.disconnect();
 window.calendarObserver=new ResizeObserver(alignHeader);
 window.calendarObserver.observe(scroller);
}
function monthView(){
 const ds=gridDays(anchor),entries=allEntries(),today=berlinDay();
 $("#calendarview").className="monthbox";
 $("#calendarview").innerHTML='<div class="monthdays">'+ds.slice(0,7).map(d=>'<b>'+fmt(d,{weekday:"short"})+'</b>').join("")+'</div><div class="monthgrid">'+ds.map(d=>{
 let v=iso(d);return '<div class="'+(d.getMonth()!==day(anchor).getMonth()?"outside ":"")+(v===today?"istoday":"")+'"><button class="daynum" data-dayweek="'+v+'">'+d.getDate()+'</button>'+entries.filter(e=>entriesOn(e,v)).map(e=>'<button class="monthitem '+(e.old?"old":"")+'" '+eventAttr(e)+' title="'+esc(e.title)+'">'+esc(clock(e.start)+" "+e.title)+'</button>').join("")+'</div>';}).join("")+'</div>';
}
