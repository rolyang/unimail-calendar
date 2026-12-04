"""Push detection and narrowly scoped writes to the authenticated mailbox."""
import imaplib
import select
import threading
import time
from analysis import ServiceError
from outgoing import find_message, sync_sent
from sync import inbox

class IdleConnection(imaplib.IMAP4_SSL):
    """Python 3.12 imaplib transport with the RFC 2177 IDLE/DONE exchange."""
    def open(self,host="",port=993,timeout=None):
        super().open(host,port,timeout)
        # A buffered reader can consume EXISTS along with the continuation,
        # leaving select() waiting on a socket with an already-buffered update.
        self.file.close()
        self.file=self.sock.makefile("rb",buffering=0)

    def listen(self,changed,interrupted,on_ready):
        tag=self._new_tag()
        self.send(tag+b" IDLE\r\n")
        while self.tagged_commands.get(tag) is None:
            if self._get_response() is None:  # continuation: server entered IDLE
                break
        if self.tagged_commands.get(tag) is not None:
            raise ServiceError("idle_unavailable")
        on_ready()
        deadline=time.monotonic()+25*60
        try:
            while not interrupted.is_set() and time.monotonic()<deadline:
                if self.untagged_responses.pop("EXISTS",None):
                    changed()
                if interrupted.is_set():
                    break
                if not self.sock.pending() and not select.select([self.sock],[],[],2)[0]:
                    continue
                self._get_response()
                if self.tagged_commands.get(tag) is not None:
                    raise ServiceError("idle_unavailable")
        finally:
            if self.tagged_commands.get(tag) is None:
                self.send(b"DONE\r\n")
                self._get_tagged_response(tag)
                if self.untagged_responses.pop("EXISTS",None):
                    changed()

class PushMonitor:
    def __init__(self,store,vault,on_new,connector=IdleConnection):
        self.store,self.vault,self.on_new=store,vault,on_new
        self.connector=connector
        self.changed=threading.Event()
        self.stopped=False
        self.mode="poll"

    def start(self):
        threading.Thread(target=self.run,daemon=True,name="IMAP IDLE").start()

    def stop(self):
        self.stopped=True
        self.changed.set()

    def run(self):
        while not self.stopped:
            self.changed.clear()
            account=self.store.prefs().get("account","")
            delay=600
            try:
                if account:
                    with inbox(account,self.vault.get("imap/"+account),self.connector) as conn:
                        # Some servers advertise IDLE only after authentication.
                        code,cap=conn.capability()
                        if code=="OK" and b"IDLE" in b" ".join(cap).upper().split():
                            self.mode="idle"
                            first=True
                            conn.untagged_responses.pop("EXISTS",None)
                            while not self.changed.is_set() and not self.stopped:
                                conn.listen(self.on_new,self.changed,self.on_new if first else lambda:None)
                                first=False
            except (OSError,ValueError,imaplib.IMAP4.error,ServiceError):
                delay=60
            finally:
                self.mode="poll"
            if not self.stopped:
                self.changed.wait(delay)

def sync_opened(store,account,conn):
    validity=(conn.response("UIDVALIDITY")[1] or [None])[0]
    if not validity:
        raise ServiceError("imap_select")
    validity=validity.decode("ascii")
    with store.db() as db:
        rows=db.execute("""SELECT r.*,m.mid FROM remote_mail r JOIN mail m ON m.id=r.mail_id
              WHERE m.account=? AND r.opened='pending'""",(account,)).fetchall()
    for r in rows:
        if r["validity"]==validity and r["uid"].isdigit():
            targets=[r["uid"]]
        else:
            targets=find_message(conn,r["mid"])
        with store.flag_lock:
            if len(targets)==1:
                if conn.uid("store",targets[0],"+FLAGS.SILENT",r"(\Seen)")[0]!="OK":
                    raise ServiceError("seen_failed")
            with store.db(True) as db:
                db.execute("UPDATE remote_mail SET opened=? WHERE mail_id=?",("done" if len(targets)==1 else "unmatched",r["mail_id"]))

class MailWrites:
    """Retry only sent-folder copies and explicit read intents, never SMTP delivery."""
    def __init__(self,outbox,vault):
        self.outbox,self.vault=outbox,vault
        self.store=outbox.store
        self.wake=threading.Event()
        self.lock=threading.Lock()
        self.error=""
        self.stopped=False

    def start(self):
        threading.Thread(target=self.run,daemon=True,name="Mailbox updates").start()

    def run(self):
        while not self.stopped:
            self.wake.clear()
            try:
                with self.lock:
                    self.flush()
                self.error=""
            except (ServiceError,ValueError,OSError) as exc:
                self.error=getattr(exc,"code","imap_network")
            self.wake.wait(600)

    def flush(self):
        account=self.store.prefs().get("account","")
        if not account:
            return
        with self.store.db() as db:
            opened=db.execute("""SELECT 1 FROM remote_mail r JOIN mail m ON m.id=r.mail_id
                 WHERE r.opened='pending' AND m.account=? LIMIT 1""",(account,)).fetchone()
            waiting=[r[0] for r in db.execute("SELECT id FROM outgoing WHERE state='copy_pending' AND account=?",(account,))]
        if not opened and not waiting:
            return
        password=self.vault.get("imap/"+account)
        errors=[]
        if opened:
            try:
                with inbox(account,password,readonly=False) as conn:
                    sync_opened(self.store,account,conn)
            except ServiceError as exc:
                errors.append(exc)
        if waiting:
            with inbox(account,password) as conn:
                for ident in waiting:
                    try:
                        sync_sent(self.outbox,ident,conn)
                    except ServiceError as exc:
                        errors.append(exc)
        if errors:
            raise errors[0]

    def reconcile(self,ident):
        with self.lock:
            item=self.outbox.detail(ident)
            account=self.store.prefs().get("account","")
            if account!=item["account"]:
                raise ServiceError("sender_mismatch")
            with inbox(account,self.vault.get("imap/"+account)) as conn:
                sync_sent(self.outbox,ident,conn)
