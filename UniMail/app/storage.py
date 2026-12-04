"""All changes to a message, its active event and its history share one transaction."""
import io
import json
import sqlite3
import tempfile
import threading
import uuid
import zipfile
from contextlib import contextmanager, closing
from pathlib import Path
from analysis import now_local, valid_time, result, validate, ServiceError
from mailparse import read_mail, readable_mail
from outgoing import SCHEMA as MAIL_SCHEMA

SCHEMA="""
CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mail(id INTEGER PRIMARY KEY, account TEXT NOT NULL, mid TEXT NOT NULL, subject TEXT NOT NULL,
 sender TEXT NOT NULL, received TEXT NOT NULL, raw BLOB NOT NULL, refs TEXT NOT NULL, attached INTEGER NOT NULL,
 facts TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '',
 decision TEXT NOT NULL DEFAULT '', event_id TEXT NOT NULL DEFAULT '', UNIQUE(account,mid));
CREATE INDEX IF NOT EXISTS mail_date ON mail(received);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,title TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,
 location TEXT NOT NULL,mail_id INTEGER,ical TEXT NOT NULL DEFAULT '',sequence INTEGER NOT NULL DEFAULT 0,
 stamp TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'active',edited INTEGER NOT NULL DEFAULT 0,
 notes TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS events_ical ON events(ical) WHERE ical!='';
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,event_id TEXT NOT NULL,title TEXT NOT NULL,
 start TEXT NOT NULL,end TEXT NOT NULL,location TEXT NOT NULL,replacement TEXT NOT NULL,mail_id INTEGER,reason TEXT NOT NULL);
"""
class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.revision=0
        # Serialize IMAP flag snapshots with the acknowledgement of a local open.
        # Opening details itself remains a local transaction even while offline.
        self.flag_lock=threading.Lock()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA + MAIL_SCHEMA + "PRAGMA user_version=2;")

    @contextmanager
    def db(self,write=False):
        db=sqlite3.connect(self.path,timeout=20)
        db.row_factory=sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
            if write:
                self.revision+=1
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def prefs(self):
        with self.db() as db:
            return dict(db.execute("SELECT k,v FROM prefs"))

    def settings(self,values):
        with self.db(True) as db:
            db.executemany("INSERT OR REPLACE INTO prefs VALUES(?,?)",values.items())

    def ingest(self,raw,account="",cursor=None,report_insert=False):
        m=readable_mail(raw)
        with self.db(True) as db:
            inserted=db.execute("""INSERT OR IGNORE INTO mail(account,mid,subject,sender,received,raw,refs,attached,state,error)
              VALUES(?,?,?,?,?,?,?,?,?,?)""",(account,m["mid"],m["subject"],m["sender"],m["received"],raw,
              json.dumps(m["references"]),len(m["attachments"]),"error" if m.get("parse_error") else "queued",
              "mail_format" if m.get("parse_error") else ""))
            local=db.execute("SELECT id FROM mail WHERE account=? AND mid=?",(account,m["mid"])).fetchone()[0]
            if cursor:
                db.execute("""INSERT INTO remote_mail(mail_id,validity,uid) VALUES(?,?,?)
                   ON CONFLICT(mail_id) DO UPDATE SET validity=excluded.validity,uid=excluded.uid""",
                   (local,cursor["uid_validity"],cursor["uid_last"]))
                db.executemany("INSERT OR REPLACE INTO prefs VALUES(?,?)",cursor.items())
            return (local,inserted.rowcount==1) if report_insert else local

    def opened(self,ident):
        with self.db(True) as db:
            if not db.execute("SELECT 1 FROM mail WHERE id=?",(ident,)).fetchone():
                raise ValueError("missing")
            db.execute("""INSERT INTO remote_mail(mail_id,opened) VALUES(?,'pending')
              ON CONFLICT(mail_id) DO UPDATE SET opened='pending'""",(ident,))

    def original(self,id):
        with self.db() as db:
            row=db.execute("SELECT * FROM mail WHERE id=?",(id,)).fetchone()
            if not row:
                raise ValueError("missing")
            return dict(row)

    def context(self,m,account):
        if not m["references"]:
            return []
        mids=m["references"][-5:]
        with self.db() as db:
            rows=db.execute("SELECT raw FROM mail WHERE account=? AND mid IN ("+",".join("?"*len(mids))+") ORDER BY received",(account,*mids)).fetchall()
        return [p["received"]+" "+p["subject"]+"\n"+p["body"] for p in (readable_mail(r[0]) for r in rows) if not p.get("parse_error")]

    def queue(self,include_errors=False):
        with self.db() as db:
            cond="state='queued' OR error='needs_key'" if include_errors else "state='queued'"
            return [r[0] for r in db.execute("SELECT id FROM mail WHERE "+cond+" ORDER BY received,id")]

    def failed(self,id,code):
        with self.db(True) as db:
            db.execute("UPDATE mail SET state='error',error=? WHERE id=? AND decision=''",(code,id))

    def snapshot(self):
        with self.db() as db:
            mails=[dict(r) for r in db.execute("""SELECT m.id,subject,sender,received,attached,state,error,decision,event_id,facts,
                COALESCE(r.opened='unread',0) AS unread FROM mail m LEFT JOIN remote_mail r ON r.mail_id=m.id
                ORDER BY received DESC,m.id DESC""")]
            minute=now_local()
            pending_until=[]
            for m in mails:
                m["facts"]=json.loads(m["facts"])
                m["unread"]=bool(m["unread"])
                if m["state"]=="pending":
                    last=max((x+"T23:59" if len(x)==10 else x for x in m["facts"].get("options",[])),default="")
                    if last<minute:
                        m["state"]="notice"
                    else:
                        pending_until.append(last)
            return {"mail":mails,"pendingUntil":min(pending_until,default=""),
                    "events":[dict(r) for r in db.execute("SELECT * FROM events WHERE status='active' ORDER BY start")],
                    "history":[dict(r) for r in db.execute("SELECT * FROM history ORDER BY start")]}

    def apply(self,id,facts,info="",when=None):
        row=self.original(id)
        mail=read_mail(row["raw"])
        cal=mail["calendar"][0] if len(mail["calendar"])==1 else {}
        identity=ical_key(row["account"],cal)
        facts=validate(facts)
        kind=facts["kind"]
        start=next(iter(facts["options"]),"")
        with self.db(True) as db:
            row=db.execute("SELECT * FROM mail WHERE id=?",(id,)).fetchone()
            if row["decision"]:
                return
            target=db.execute("SELECT * FROM events WHERE ical=?",(identity,)).fetchone() if identity else None
            if target is None and row["event_id"]:
                target=db.execute("SELECT * FROM events WHERE id=?",(row["event_id"],)).fetchone()
            if target is None and (kind in ("reschedule","cancel") or facts["old_start"] or kind=="confirmed" or identity or (kind=="proposal" and is_move(facts["quote"]))):
                target=thread_event(db,row,facts["old_start"])
                if target and identity and target["ical"] and target["ical"]!=identity:
                    target=None
                if target and kind in ("confirmed","defense") and start!=target["start"] and not facts["old_start"] and not is_move(facts["quote"]):
                    target=None
            state="notice"
            eid=target["id"] if target else ""
            if kind=="cancel":
                if target and target["status"]=="active" and not stale(target,cal):
                    archive(db,target,"",id,"cancel")
                    db.execute("UPDATE events SET status='cancelled',sequence=?,stamp=? WHERE id=?",(cal.get("sequence",0),cal.get("stamp",""),eid))
                    db.execute("UPDATE mail SET state='notice',error='cancelled',decision='cancelled' WHERE event_id=? AND state='calendar'",(eid,))
                    info="cancelled"
                elif not target:
                    info="unmatched"
            elif kind=="proposal" and start:
                state="pending" if any(upcoming(x,when) for x in facts["options"]) else "notice"
            elif kind in ("confirmed","defense","reschedule") and start and len(facts["options"])==1:
                if target and (target["status"]=="deleted" or stale(target,cal)):
                    info="kept"
                elif target and target["edited"] and target["start"]!=start:
                    state="pending" if upcoming(start,when) else "notice"
                elif kind=="reschedule" and not target:
                    state="pending" if upcoming(start,when) else "notice"
                    info="unmatched"
                else:
                    if target and target["start"]!=start:
                        info="moved"
                    eid=place(db,row,facts,start,target,identity,cal)
                    state="calendar"
                    refs=json.loads(row["refs"])
                    for mid in set(refs):
                        previous=db.execute("SELECT id,facts FROM mail WHERE mid=? AND account=? AND state='pending' AND decision=''",(mid,row["account"])).fetchone()
                        if previous and start in json.loads(previous["facts"]).get("options",[]):
                            db.execute("UPDATE mail SET state='calendar',event_id=?,decision='confirmed' WHERE id=?",(eid,previous["id"]))
            db.execute("UPDATE mail SET facts=?,state=?,error=?,event_id=? WHERE id=?",(json.dumps(facts,ensure_ascii=False),state,info,eid,id))

    def decide(self,id,action,start=""):
        with self.db(True) as db:
            row=db.execute("SELECT * FROM mail WHERE id=?",(id,)).fetchone()
            if not row:
                raise ValueError("missing")
            if action=="dismiss":
                db.execute("UPDATE mail SET state='notice',decision='dismiss' WHERE id=?",(id,))
                return
            facts=json.loads(row["facts"])
            if not valid_time(start) or start not in facts.get("options",[]):
                raise ValueError("invalid_date")
            if row["state"]=="calendar":
                return
            cal=read_mail(row["raw"])["calendar"]
            cal=cal[0] if len(cal)==1 else {}
            identity=ical_key(row["account"],cal)
            target=db.execute("SELECT * FROM events WHERE id=?",(row["event_id"],)).fetchone() if row["event_id"] else None
            if not target and identity:
                target=db.execute("SELECT * FROM events WHERE ical=?",(identity,)).fetchone()
            eid=place(db,row,facts,start,target,identity,cal)
            db.execute("UPDATE mail SET state='calendar',decision='added',event_id=? WHERE id=?",(eid,id))

    def edit(self,values):
        title=str(values.get("title","")).strip()
        start,end=values.get("start",""),values.get("end","")
        if not title or not valid_time(start) or (end and (not valid_time(end) or end<=start)):
            raise ValueError("invalid_date")
        eid=values.get("id")
        fields=(title,start,end,str(values.get("location","")),str(values.get("notes","")))
        with self.db(True) as db:
            if eid:
                row=db.execute("SELECT * FROM events WHERE id=? AND status='active'",(eid,)).fetchone()
                if not row:
                    raise ValueError("missing")
                if row["start"]!=start and row["mail_id"]:
                    archive(db,row,start,row["mail_id"],"move")
                db.execute("UPDATE events SET title=?,start=?,end=?,location=?,notes=?,edited=1 WHERE id=?",(*fields,eid))
            else:
                eid=uuid.uuid4().hex
                db.execute("INSERT INTO events(title,start,end,location,notes,id,edited) VALUES(?,?,?,?,?,?,1)",(*fields,eid))
        return eid

    def delete_event(self,eid):
        with self.db(True) as db:
            db.execute("UPDATE events SET status='deleted',edited=1 WHERE id=?",(eid,))
            db.execute("UPDATE mail SET state='notice',decision='removed' WHERE event_id=?",(eid,))

    def backup(self):
        with tempfile.TemporaryDirectory() as folder:
            fn=Path(folder)/"calendar.sqlite"
            with self.db() as db,closing(sqlite3.connect(fn)) as copy:
                db.backup(copy)
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
                z.write(fn,"calendar.sqlite")
            return buf.getvalue()

    def restore(self,data):
        try:
            with tempfile.TemporaryDirectory() as folder,zipfile.ZipFile(io.BytesIO(data)) as z:
                item=z.getinfo("calendar.sqlite")
                if item.file_size>2*1024**3:
                    raise ValueError("backup_invalid")
                fn=Path(folder)/"backup.sqlite"
                with z.open(item) as src,fn.open("wb") as out:
                    import shutil
                    shutil.copyfileobj(src,out)
                with closing(sqlite3.connect(fn.as_uri()+"?mode=ro&immutable=1",uri=True)) as src,self.db(True) as db:
                    src.execute("PRAGMA trusted_schema=OFF")
                    version=src.execute("PRAGMA user_version").fetchone()[0]
                    if version not in (1,2) or src.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                        raise ValueError("backup_invalid")
                    for table in ("prefs","mail","events","history","remote_mail","outgoing","out_files"):
                        db.execute("DELETE FROM "+table)
                        if version==1 and table in ("remote_mail","outgoing","out_files"):
                            continue
                        if src.execute("SELECT type FROM sqlite_master WHERE name=?",(table,)).fetchone()!=("table",):
                            raise ValueError("backup_invalid")
                        cols=[r[1] for r in db.execute("PRAGMA table_info("+table+")")]
                        rows=src.execute("SELECT "+",".join(cols)+" FROM "+table)
                        db.executemany("INSERT INTO "+table+" VALUES("+",".join("?"*len(cols))+")",rows)
                    db.execute("UPDATE outgoing SET state='unknown',problem='delivery_unknown' WHERE state='transmitting'")
                    db.execute("UPDATE outgoing SET state='draft' WHERE state='preparing'")
        except (sqlite3.Error,zipfile.BadZipFile,KeyError,OSError):
            raise ValueError("backup_invalid") from None

def upcoming(start,when=None):
    now=when or now_local()
    return start>=now[:10] if len(start)==10 else start>=now

def is_move(text):
    import re
    return bool(re.search(r"reschedul|verleg|verschieb|verschob|move (?:it|our|the)|改期|改到",text,re.I))

def ical_key(account,c):
    return "\n".join((account,c.get("organizer","").lower(),c["uid"],c.get("recurrence",""))) if c.get("uid") else ""

def stale(event,c):
    if not c.get("uid"):
        return False
    return (c.get("sequence",0),c.get("stamp","")) < (event["sequence"],event["stamp"])

def thread_event(db,row,old_start):
    refs=json.loads(row["refs"])[-20:]
    if not refs:
        return None
    ids=[r[0] for r in db.execute("SELECT DISTINCT event_id FROM mail WHERE account=? AND mid IN ("+",".join("?"*len(refs))+") AND event_id!=''",(row["account"],*refs))]
    matches=[db.execute("SELECT * FROM events WHERE id=?",(i,)).fetchone() for i in ids]
    matches=[r for r in matches if r and (not old_start or r["start"]==old_start)]
    return matches[0] if len(matches)==1 else None

def archive(db,e,new,mid,reason):
    db.execute("INSERT INTO history(event_id,title,start,end,location,replacement,mail_id,reason) VALUES(?,?,?,?,?,?,?,?)",
               (e["id"],e["title"],e["start"],e["end"],e["location"],new,mid,reason))

def place(db,row,f,start,target,identity,c):
    end=f.get("end","")
    end=end if end and end>start and len(f.get("options",[]))==1 else ""
    if target:
        eid=target["id"]
        if target["start"]!=start:
            archive(db,target,start,row["id"],"move")
        if target["edited"] and target["start"]==start:
            return eid
        db.execute("""UPDATE events SET start=?,end=?,location=?,mail_id=?,ical=?,sequence=?,stamp=?,status='active' WHERE id=?""",
          (start,end,f.get("location") or target["location"],row["id"],identity or target["ical"],c.get("sequence",target["sequence"]),c.get("stamp",target["stamp"]),eid))
    else:
        eid=uuid.uuid4().hex
        db.execute("INSERT INTO events(id,title,start,end,location,mail_id,ical,sequence,stamp) VALUES(?,?,?,?,?,?,?,?,?)",
                   (eid,row["subject"] or c.get("title",""),start,end,f.get("location",""),row["id"],identity,c.get("sequence",0),c.get("stamp","")))
    return eid
