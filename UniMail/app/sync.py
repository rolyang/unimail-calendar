"""Read-only IMAP synchronisation and independently retryable local analysis."""
import imaplib
import re
import ssl
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.message import EmailMessage
from analysis import ServiceError, analyze, classify_api, now_local
from mailparse import BERLIN, readable_mail
from outgoing import find_message

HOST="imap.uni-stuttgart.de"
MONTHS="Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

@contextmanager
def inbox(account,password,connector=imaplib.IMAP4_SSL,readonly=True):
    if not (account and password):
        raise ServiceError("needs_mail")
    conn=None
    try:
        try:
            conn=connector(HOST,993,ssl_context=ssl.create_default_context(),timeout=30)
        except OSError:
            raise ServiceError("imap_network") from None
        try:
            conn.login(account.split("@",1)[0],password)
        except imaplib.IMAP4.error:
            raise ServiceError("imap_auth") from None
        status,_=conn.select("INBOX",readonly=readonly)
        if status!="OK":
            raise ServiceError("imap_select")
        yield conn
    except (OSError,imaplib.IMAP4.error):
        raise ServiceError("imap_network") from None
    finally:
        if conn:
            try:
                conn.logout()
            except (OSError,imaplib.IMAP4.error):
                pass

def sync_read_flags(store,conn,account,validity):
    # Older backups can lack UID mappings. Resolve the exact Message-ID once per
    # UIDVALIDITY, including messages outside the current historical import window.
    with store.db() as db:
        missing=db.execute("""SELECT m.id,m.mid FROM mail m LEFT JOIN remote_mail r ON r.mail_id=m.id
            WHERE m.account=? AND (r.mail_id IS NULL OR r.validity!=?)""",(account,validity)).fetchall()
    for row in missing:
        targets=find_message(conn,row["mid"])
        uid=targets[0].decode("ascii") if len(targets)==1 else ""
        with store.db(True) as db:
            db.execute("""INSERT INTO remote_mail(mail_id,validity,uid) VALUES(?,?,?)
                ON CONFLICT(mail_id) DO UPDATE SET validity=excluded.validity,uid=excluded.uid""",
                (row["id"],validity,uid))

    with store.db() as db:
        rows=db.execute("""SELECT r.mail_id,r.uid,r.opened FROM remote_mail r JOIN mail m ON m.id=r.mail_id
            WHERE m.account=? AND r.validity=? AND r.uid!=''""",(account,validity)).fetchall()
    for start in range(0,len(rows),300):
        batch={r["uid"]:r for r in rows[start:start+300] if r["uid"].isascii() and r["uid"].isdigit()}
        if not batch:
            continue
        # A local read can be queued during FETCH. Keep it until STORE succeeds,
        # and prevent an older FETCH from overwriting an acknowledged STORE.
        with store.flag_lock:
            tag,parts=conn.uid("fetch",",".join(batch),"(UID FLAGS)")
            if tag!="OK":
                raise ServiceError("imap_fetch")
            changes=[]
            for part in parts:
                if not isinstance(part,bytes):
                    continue
                uid=re.search(rb"(?:\s|\()UID (\d+)(?=[\s)])",part,re.I)
                flags=re.search(rb"(?:\s|\()FLAGS \(([^)]*)\)",part,re.I)
                if uid and flags:
                    row=batch.get(uid[1].decode("ascii"))
                    state="done" if b"\\seen" in flags[1].lower().split() else "unread"
                    if row and row["opened"]!=state:
                        changes.append((state,row["mail_id"],validity,row["uid"]))
            if changes:
                with store.db(True) as db:
                    db.executemany("""UPDATE remote_mail SET opened=?
                        WHERE mail_id=? AND validity=? AND uid=? AND opened!='pending'""",changes)

def fetch_new(store,account,password,days,on_progress,connector=imaplib.IMAP4_SSL,on_new=None):
    prefs=store.prefs()
    with inbox(account,password,connector) as conn:
        def response(name):
            value=conn.response(name)[1]
            return value[0].decode("ascii") if value and value[0] else ""
        validity=response("UIDVALIDITY")
        next_uid=response("UIDNEXT")
        if not validity:
            raise ServiceError("imap_select")
        same=prefs.get("uid_account")==account and prefs.get("uid_validity")==validity
        last=int(prefs.get("uid_last",0)) if same else 0
        since=datetime.now(BERLIN)-timedelta(days=days)
        date=f"{since.day:02}-{MONTHS[since.month-1]}-{since.year}"
        criteria=("UID",str(last+1)+":*") if last else ("SINCE",date)
        tag,data=conn.uid("search",None,*criteria)
        if tag!="OK":
            raise ServiceError("imap_search")
        uids=sorted(int(u) for u in data[0].split() if int(u)>last)
        cursor={"uid_account":account,"uid_validity":validity}
        # Pin the import boundary before the first FETCH so an interrupted first
        # sync cannot turn the rest of the historical import into notifications.
        boundary_key="notify_floor/"+account+"/"+validity
        floor=int(prefs.get(boundary_key,last if same else max(uids,default=0)))
        if boundary_key not in prefs:
            store.settings({boundary_key:str(floor)})
        for index,uid in enumerate(uids):
            tag,parts=conn.uid("fetch",str(uid),"(BODY.PEEK[])")
            if tag!="OK":
                raise ServiceError("imap_fetch")
            literals=[p[1] for p in parts if isinstance(p,tuple) and isinstance(p[1],bytes)]
            if literals:
                local,inserted=store.ingest(literals[0],account,cursor|{"uid_last":str(uid)},report_insert=True)
                if inserted and uid>floor and on_new:
                    on_new(local)
            else:
                # The message may have been expunged after SEARCH. Retry other anomalies.
                tag,present=conn.uid("search",None,"UID",str(uid))
                if tag!="OK" or (present and present[0].strip()):
                    raise ServiceError("imap_fetch")
                store.settings(cursor|{"uid_last":str(uid)})
            on_progress(index+1,len(uids))
        if not uids and next_uid.isdigit():
            store.settings(cursor|{"uid_last":str(max(last,int(next_uid)-1))})
        sync_read_flags(store,conn,account,validity)
    store.settings({"last_sync":now_local()})

class Worker:
    def __init__(self,store,vault):
        self.store,self.vault=store,vault
        self.lock=threading.Lock()
        self.status={"busy":False,"phase":"idle","error":"","done":0,"total":0}
        self.stopping=False
        self.on_new=None
        self.fetch_lock=threading.Lock()

    def begin(self,task,*args):
        if not self.lock.acquire(False):
            raise ServiceError("busy")
        self.status={"busy":True,"phase":task,"error":"","done":0,"total":0}
        def work():
            try:
                getattr(self,"do_"+task)(*args)
            except (ServiceError,ValueError) as e:
                self.status["error"]=str(e)
            except Exception:
                self.status["error"]="internal_error"
            finally:
                self.status["busy"]=False
                self.status["phase"]="idle"
                self.lock.release()
        threading.Thread(target=work,daemon=True).start()

    def do_testmail(self):
        account=self.store.prefs().get("account","")
        with inbox(account,self.vault.get("imap/"+account)):
            self.status["message"]="test_ok"

    def do_testai(self):
        m={"subject":"Connection test","received":now_local(),"body":"This is a neutral test notification.","calendar":[]}
        classify_api(m,self.vault.get("openai"))
        self.status["message"]="test_ok"

    def progress(self,done,total):
        self.status.update(done=done,total=total)

    def do_sync(self):
        p=self.store.prefs()
        account=p.get("account","")
        fetch_error=None
        if account:
            try:
                self.receive(account,p)
            except ServiceError as e:
                fetch_error=e
        self.do_queue()
        if fetch_error:
            raise fetch_error
        self.status["message"]="sync_ok" if account else "needs_mail"

    def receive(self,account,p):
        with self.fetch_lock:
            arrived=[]
            try:
                fetch_new(self.store,account,self.vault.get("imap/"+account),int(p.get("days",30)),
                          self.progress,on_new=arrived.append)
            finally:
                if arrived and self.on_new:
                    self.on_new(arrived)

    def do_queue(self):
        key=self.vault.get("openai")
        ids=self.store.queue(bool(key))
        self.status.update(phase="analyzing",done=0,total=len(ids))
        provider_error=""
        for index,id in enumerate(ids):
            if self.stopping:
                break
            try:
                self.one(id,key,provider_error)
            except ServiceError as e:
                if e.code.startswith("api_"):
                    provider_error=e.code
                    self.status["error"]=e.code
            self.progress(index+1,len(ids))

    def do_retry(self,id):
        self.one(id,self.vault.get("openai"))

    def one(self,id,key,provider_error=""):
        row=self.store.original(id)
        mail=readable_mail(row["raw"])
        if mail.get("parse_error"):
            self.store.failed(id,"mail_format")
            raise ServiceError("mail_format")
        if row["decision"]:
            return
        try:
            def provider(m,k,c):
                if provider_error:
                    raise ServiceError(provider_error)
                return classify_api(m,k,c)
            facts,info=analyze(mail,key,self.store.context(mail,row["account"]),provider)
            self.store.apply(id,facts,info)
        except ServiceError as e:
            self.store.failed(id,e.code)
            raise
