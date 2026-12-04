"""Read MIME envelopes, calendar invitations and attachments without remote content."""
import hashlib
import re
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser, BytesHeaderParser
from email.utils import parsedate_to_datetime
from html import escape
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
ZONE_ALIASES = {"w. europe standard time": "Europe/Berlin",
                "central europe standard time": "Europe/Budapest",
                "central european standard time": "Europe/Warsaw",
                "romance standard time": "Europe/Paris", "gmt standard time": "Europe/London"}

class ReaderHTML(HTMLParser):
    blocks = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "blockquote", "hr", "pre"}
    allowed = blocks | {"b","i","em","strong","u","s","a","span","ul","ol","table","td","th","tbody","thead","code","h4","sup","sub"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.html = [], []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style","script","head","object","iframe"}:
            self.skip += 1
        if self.skip or tag not in self.allowed:
            return
        if tag in self.blocks:
            self.text.append("\n")
        href = dict(attrs).get("href") or ""
        link = ' href="' + escape(href, quote=True) + '" rel="noreferrer noopener" target="_blank"' if tag=="a" and re.match(r"^https?://", href,re.I) else ""
        self.html.append("<"+tag+link+">")

    def handle_endtag(self, tag):
        if tag in {"style","script","head","object","iframe"}:
            self.skip = max(0,self.skip-1)
        elif not self.skip and tag in self.allowed:
            self.html.append("</"+tag+">")
            if tag in self.blocks:
                self.text.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)
            self.html.append(escape(data))

def parse_mime(raw):
    return BytesParser(policy=policy.default).parsebytes(raw)

def content(part):
    if not part:
        return ""
    data = part.get_payload(decode=True) or b""
    try:
        return data.decode(part.get_content_charset() or "utf-8", "replace")
    except LookupError:
        return data.decode("utf-8","replace")

def attachments(msg):
    for part in msg.iter_attachments() if msg.is_multipart() else ():
        if part.get_content_maintype()=="multipart" and not part.get_filename():
            yield from attachments(part)
        else:
            yield part
    # Some multipart/related messages expose nested parts only via the main body.
    if msg.is_multipart():
        main=msg.get_body(preferencelist=("related",))
        if main is not None and main is not msg:
            yield from main.iter_attachments()

def files(msg):
    seen=set()
    result=[]
    for p in list(attachments(msg))+list(msg.walk()):
        if id(p) in seen:
            continue
        if p.get_filename() or p.get_content_disposition()=="attachment" or p.get_content_type() in ("text/calendar","application/ics"):
            seen.add(id(p))
            result.append(p)
    return result

def attachment_data(p):
    data=p.get_payload(decode=True)
    if data is not None:
        return data
    parts=p.get_payload()
    return parts[0].as_bytes(policy=policy.SMTP) if isinstance(parts,list) and parts else b""

def message_parts(part):
    """Exclude attached messages from the enclosing message's meeting invitations."""
    yield part
    if part.get_content_maintype()=="multipart" and not part.get_filename():
        for child in part.iter_parts():
            yield from message_parts(child)

def calendar_time(value, params):
    if not value:
        return ""
    if re.fullmatch(r"\d{8}",value):
        return datetime.strptime(value,"%Y%m%d").date().isoformat()
    value=value.strip()
    moment=datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S" if len(value.rstrip("Z"))==15 else "%Y%m%dT%H%M")
    tzid=params.get("TZID","Europe/Berlin").strip('"')
    zone=timezone.utc if value.endswith("Z") else ZoneInfo(ZONE_ALIASES.get(tzid.lower(),tzid))
    return moment.replace(tzinfo=zone).astimezone(BERLIN).strftime("%Y-%m-%dT%H:%M")

def unescape_ics(value):
    return re.sub(r"\\([nN,;\\])",lambda m:"\n" if m[1].lower()=="n" else m[1],value)

def calendar_items(text):
    # Unfold continuation lines before interpreting fields; ignore nested VALARMs.
    lines=re.sub(r"\r?\n[ \t]","",text).splitlines()
    result, current, depth, method=[],None,0,""
    for line in lines:
        if ":" not in line:
            continue
        head, value=re.split(r':(?=(?:[^"]*"[^"]*")*[^"]*$)',line,1) if '"' in line and re.search(r':(?=(?:[^"]*"[^"]*")*[^"]*$)',line) else line.split(":",1)
        parts=head.split(";")
        key=parts[0].upper()
        params={p.split("=",1)[0].upper():p.split("=",1)[1] for p in parts[1:] if "=" in p}
        if key=="METHOD":
            method=value.upper()
        if key=="BEGIN" and value.upper()=="VEVENT":
            current={"attendees":[],"sequence":0,"method":method,"start":"","end":"","location":"","title":"","uid":"","stamp":"","organizer":"","recurrence":"","recurring":False}
            depth=0
        elif current is None:
            continue
        elif key=="END" and value.upper()=="VEVENT":
            result.append(current)
            current=None
        elif key=="BEGIN":
            depth+=1
        elif key=="END":
            depth=max(0,depth-1)
        elif depth:
            continue
        elif key in ("DTSTART","DTEND","RECURRENCE-ID"):
            try:
                current[{"DTSTART":"start","DTEND":"end","RECURRENCE-ID":"recurrence"}[key]]=calendar_time(value,params)
            except (ValueError, KeyError):
                current["invalid_time"]=True
        elif key=="SEQUENCE":
            current["sequence"]=int(value) if value.isdecimal() else 0
        elif key=="RRULE":
            current["recurring"]=True
        elif key=="ATTENDEE":
            current["attendees"].append([value.lower().removeprefix("mailto:"),params.get("ROLE","REQ-PARTICIPANT")])
        elif key in ("UID","SUMMARY","LOCATION","ORGANIZER","STATUS","DTSTAMP","DESCRIPTION"):
            name={"UID":"uid","SUMMARY":"title","LOCATION":"location","ORGANIZER":"organizer","STATUS":"status","DTSTAMP":"stamp","DESCRIPTION":"description"}[key]
            current[name]=unescape_ics(value)
    return result

def read_mail(raw, fallback_date=None):
    msg=parse_mime(raw)
    html=ReaderHTML()
    html.feed(content(msg.get_body(preferencelist=("html",))))
    plain=content(msg.get_body(preferencelist=("plain",))) or "".join(html.text)
    try:
        sent=parsedate_to_datetime(str(msg["Date"]))
        if sent.tzinfo is None:
            sent=sent.replace(tzinfo=BERLIN)
    except (ValueError,TypeError,OverflowError):
        sent=fallback_date or datetime.now(BERLIN)
    parts=files(msg)
    items=[]
    for p in message_parts(msg):
        if p.get_content_type() in ("text/calendar","application/ics","application/icalendar") or (p.get_filename() or "").lower().endswith((".ics",".vcs")):
            for item in calendar_items(content(p)):
                if not item["method"]:
                    item["method"]=(p.get_param("method") or "").upper()
                if item not in items:
                    items.append(item)
    return {"mid":str(msg.get("Message-ID","")).strip() or hashlib.sha256(raw).hexdigest(),
            "subject":str(msg.get("Subject","")), "sender":str(msg.get("From","")),
            "to":str(msg.get("To","")),"cc":str(msg.get("Cc","")),
            "received":sent.astimezone(BERLIN).strftime("%Y-%m-%dT%H:%M"),
            "references":re.findall(r"<[^>]+>",str(msg.get("References",""))+" "+str(msg.get("In-Reply-To",""))),
            "body":plain,"html":"".join(html.html),"headers":[(k,str(v)) for k,v in msg.items()],
            "attachments":[{"name":p.get_filename() or ("event.ics" if p.get_content_type()=="text/calendar" else "attachment"),"type":p.get_content_type()} for p in parts],
            "calendar":items}

def readable_mail(raw):
    """Keep an unusual message and allow subsequent UIDs to sync even if MIME parsing fails."""
    try:
        return read_mail(raw)
    except Exception:
        header=BytesHeaderParser(policy=policy.compat32).parsebytes(raw)
        def field(name):
            return str(header.get(name,"")).encode("utf-8","replace").decode()
        return {"mid":field("Message-ID") or hashlib.sha256(raw).hexdigest(),
                "subject":field("Subject"),"sender":field("From"),"to":field("To"),"cc":field("Cc"),
                "received":datetime.now(BERLIN).strftime("%Y-%m-%dT%H:%M"),"references":[],
                "body":raw.decode("utf-8","replace"),"html":"","headers":[],"calendar":[],
                "attachments":[],"parse_error":True}
