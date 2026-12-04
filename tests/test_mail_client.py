"""No external mail servers or user credentials are accessed by these tests."""
import io
import sqlite3
import tempfile
import threading
import os
import unittest
import zipfile
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch
from test_calendar import ACCOUNT, Store, message, parse_mime, result
from analysis import ServiceError
from background import IdleConnection, sync_opened
from outgoing import Outbox, sync_sent
from sync import fetch_new

class Server:
    def __init__(self,*args,**kwargs):
        self.uidvalidity=b"55"
        self.box="INBOX"
        self.inbox={1:message(1,"Old mail","Body")}
        self.sent={}
        self.read=[]
        self.seen=set()
        self.appends=0
        self.drop_append=False

    def select(self,name,readonly=True):
        self.box=name
        return "OK",[]
    def login(self,*a): pass
    def logout(self): pass
    def response(self,name):
        return name,[self.uidvalidity if name=="UIDVALIDITY" else str(max(self.inbox,default=0)+1).encode()]
    def list(self):
        return "OK",[b'(\\HasNoChildren \\Sent) "/" "Gesendete Elemente"']
    def uid(self,op,*args):
        messages=self.inbox if self.box=="INBOX" else self.sent
        if op=="search":
            if "HEADER" in args:
                key=args[-1].strip('"')
                ids=[i for i,raw in messages.items() if parse_mime(raw)["Message-ID"]==key]
            else:
                ids=list(messages)
            return "OK",[" ".join(map(str,ids)).encode()]
        if op=="fetch":
            if args[1]=="(UID FLAGS)":
                parts=[]
                for uid in map(int,args[0].split(",")):
                    if uid in messages:
                        flags=b"\\Seen \\Answered" if uid in self.seen else b"\\Flagged"
                        parts.append(b"1 (FLAGS ("+flags+b") UID "+str(uid).encode()+b")")
                return "OK",parts
            return "OK",[(b"metadata",messages[int(args[0])])]
        if op=="store":
            self.read.append(int(args[0]))
            self.seen.add(int(args[0]))
            return "OK",[]
        raise AssertionError(op)
    def append(self,folder,flags,date,raw):
        self.appends+=1
        self.sent[len(self.sent)+1]=raw
        if self.drop_append:
            self.drop_append=False
            raise OSError("lost response")
        return "OK",[]

class SMTP:
    def __init__(self):
        self.rcpts=[]
        self.messages=[]
        self.reject=None
        self.disconnect=False
    def __call__(self,*args,**kwargs):return self
    def login(self,*args):pass
    def close(self):pass
    def mail(self,addr,options=()):return 250,b""
    def rcpt(self,addr):
        self.rcpts.append(addr)
        return (550 if addr==self.reject else 250),b""
    def data(self,wire):
        self.messages.append(wire)
        if self.disconnect:raise ConnectionResetError()
        return 250,b"ok"

class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/"mail.sqlite")
        self.store.settings({"account":ACCOUNT})
        self.box=Outbox(self.store)
        self.server=Server()
        self.smtp=SMTP()
    def tearDown(self):
        self.tmp.cleanup()
    def test_development_profile_uses_separate_credential_targets(self):
        from vault import Vault
        with patch.dict(os.environ,{"LOCALAPPDATA":self.tmp.name}):
            root=Path(self.tmp.name)
            default=Vault(root/"UniMail Calendar").prefix
            preview=Vault(root/"preview").prefix
            self.assertEqual(default,"UniMail-Calendar/")
            self.assertNotEqual(default,preview)
            self.assertEqual(preview,Vault(root/"preview").prefix)
            self.assertNotEqual(preview,Vault(root/"other").prefix)
    def draft(self):
        d=self.box.create()|{"to":"One <one@example.invalid>, Two <two@example.invalid>",
                              "bcc":"blind@example.invalid","subject":"Morgen","body":"Überprüfung"}
        d["rev"]=self.box.save(d|{"editor":"window","serial":1})
        return d
    def send(self,d):
        self.box.submit(d["id"],ACCOUNT,"test",d["rev"],self.smtp)
    def test_submit_once_hidden_bcc_and_archive(self):
        d=self.draft()
        self.box.attachment(d["id"],"Übung.txt","Text 中文".encode())
        self.send(d)
        self.assertEqual(self.box.detail(d["id"])["state"],"copy_pending")
        self.assertEqual(self.smtp.rcpts,["one@example.invalid","two@example.invalid","blind@example.invalid"])
        wire=parse_mime(self.smtp.messages[0])
        self.assertNotIn("Bcc",wire)
        self.assertEqual(next(wire.iter_attachments()).get_filename(),"Übung.txt")
        with self.assertRaises(ValueError):self.send(d)
        self.server.drop_append=True
        with self.assertRaises(OSError):sync_sent(self.box,d["id"],self.server)
        sync_sent(self.box,d["id"],self.server)
        self.assertEqual(self.server.appends,1)
        self.assertEqual(parse_mime(self.server.sent[1])["Bcc"],"blind@example.invalid")
        self.assertEqual(self.box.detail(d["id"])["state"],"sent")
    def test_rejected_recipient_never_partially_delivers(self):
        d=self.draft();self.smtp.reject="two@example.invalid"
        with self.assertRaisesRegex(ServiceError,"smtp_recipient"):self.send(d)
        self.assertFalse(self.smtp.messages)
        self.assertEqual(self.box.detail(d["id"])["state"],"draft")
    def test_delivery_uncertain_requires_explicit_reconciliation(self):
        d=self.draft();self.smtp.disconnect=True
        with self.assertRaisesRegex(ServiceError,"delivery_unknown"):self.send(d)
        with self.assertRaises(ValueError):self.send(d)
        with self.assertRaisesRegex(ServiceError,"delivery_unknown"):sync_sent(self.box,d["id"],self.server)
        self.assertFalse(self.server.sent)
        self.server.sent[1]=self.smtp.messages[0]
        sync_sent(self.box,d["id"],self.server)
        self.assertEqual(self.box.detail(d["id"])["state"],"sent")
        self.assertEqual(len(self.smtp.messages),1)
    def test_reply_all_list_forward_and_attachment(self):
        msg=EmailMessage()
        msg["From"]="Author <author@example.invalid>"
        msg["Reply-To"]="list@example.invalid"
        msg["List-Post"]="<mailto:list@example.invalid>"
        msg["To"]=ACCOUNT+", colleague@example.invalid"
        msg["Cc"]="Colleague <colleague@example.invalid>, third@example.invalid"
        msg["Subject"]="Termin";msg["Message-ID"]="<discussion@example.invalid>"
        msg.set_content("Morgen?");msg.add_attachment(b"abc",maintype="application",subtype="pdf",filename="Paper.pdf")
        mid=self.store.ingest(msg.as_bytes(),ACCOUNT)
        reply=self.box.create("replyall",mid)
        self.assertEqual(reply["to"],"list@example.invalid, colleague@example.invalid")
        self.assertEqual(reply["cc"],"third@example.invalid")
        self.assertEqual(reply["lists"],["list@example.invalid"])
        self.assertEqual(reply["refs"],["<discussion@example.invalid>"])
        forward=self.box.create("forward",mid)
        self.assertFalse(forward["to"]);self.assertEqual(forward["files"][0]["name"],"Paper.pdf")
    def test_draft_backup_recovery_and_concurrent_save(self):
        d=self.draft()
        self.box.attachment(d["id"],"notes.txt",b"123")
        v=self.box.save(d|{"serial":2,"editor":"window","body":"last edit"})
        self.assertEqual(self.box.save(d|{"serial":1,"editor":"window","body":"old"}),v)
        with self.assertRaisesRegex(ValueError,"draft_conflict"):
            self.box.save(d|{"serial":1,"editor":"other"})
        backup=self.store.backup()
        self.box.discard(d["id"]);self.store.restore(backup)
        out=self.box.detail(d["id"])
        self.assertEqual(out["body"],"last edit");self.assertEqual(out["files"][0]["size"],3)
        self.box.status(d["id"],"transmitting");self.box.recover()
        self.assertEqual(self.box.detail(d["id"])["state"],"unknown")
    def test_history_quiet_grouped_arrivals_only_and_seen(self):
        notices=[]
        def fetch():
            fetch_new(self.store,ACCOUNT,"test",30,lambda *a:None,lambda *a,**kw:self.server,notices.append)
        fetch()
        self.assertFalse(notices);self.assertFalse(self.server.read)
        self.server.inbox[2]=message(2,"New A","Hello")
        self.server.inbox[3]=message(3,"New B","Hello")
        fetch();fetch()
        self.assertEqual(len(notices),2)
        sync_opened(self.store,ACCOUNT,self.server)
        self.assertFalse(self.server.read)
        self.store.opened(notices[0])
        # Changed mailbox numbering must resolve the exact Message-ID again.
        self.server.uidvalidity=b"56";self.server.inbox[8]=self.server.inbox.pop(2)
        sync_opened(self.store,ACCOUNT,self.server)
        self.assertEqual(self.server.read,[8])
    def test_v1_backup_import(self):
        src=Path(self.tmp.name)/"legacy.sqlite"
        with closing(sqlite3.connect(src)) as db,db:
            with self.store.db() as live:live.backup(db)
            for name in ("remote_mail","outgoing","out_files"):db.execute("DROP TABLE "+name)
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT OR REPLACE INTO prefs VALUES('language','de')")
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,"w") as z:z.write(src,"calendar.sqlite")
        self.draft()
        self.store.restore(archive.getvalue())
        self.assertEqual(self.store.prefs()["language"],"de");self.assertEqual(self.box.summaries(),[])

    def test_sidebar_flags_follow_webmail_and_preserve_offline_open(self):
        self.server.inbox[2]=message(2,"Proposal","Tomorrow?")
        self.server.seen.add(1)
        arrivals=[]
        def fetch():
            fetch_new(self.store,ACCOUNT,"test",30,lambda *a:None,lambda *a,**kw:self.server,arrivals.append)
        def unread():
            return {m["subject"] for m in self.store.snapshot()["mail"] if m["unread"]}
        fetch()
        self.assertEqual(unread(),{"Proposal"})
        self.server.seen={2}
        fetch()
        self.assertEqual(unread(),{"Old mail"})
        self.assertEqual(self.server.read,[])
        ident=next(m["id"] for m in self.store.snapshot()["mail"] if m["subject"]=="Old mail")
        self.store.opened(ident)
        self.assertEqual(unread(),set())
        fetch()  # Remote still says unread while our write is pending.
        self.assertEqual(unread(),set())
        sync_opened(self.store,ACCOUNT,self.server)
        self.assertEqual(self.server.read,[1])
        self.server.seen.remove(1)
        fetch()
        self.assertEqual(unread(),{"Old mail"})
        self.assertFalse(arrivals)
        backup=self.store.backup()
        self.store.opened(ident)
        self.store.restore(backup)
        self.assertEqual(unread(),{"Old mail"})

    def test_existing_flags_recovered_without_using_stale_uids(self):
        def fetch():
            fetch_new(self.store,ACCOUNT,"test",30,lambda *a:None,lambda *a,**kw:self.server)
        fetch()
        with self.store.db(True) as db:
            db.execute("DELETE FROM remote_mail")  # Same cursor, pre-UID backup.
        fetch()
        self.assertTrue(self.store.snapshot()["mail"][0]["unread"])
        self.server.uidvalidity=b"56"
        self.server.inbox[9]=self.server.inbox[1]
        self.server.inbox[1]=message(3,"Different message","Different body")
        self.server.seen={9}
        fetch()
        self.assertEqual({m["subject"] for m in self.store.snapshot()["mail"] if m["unread"]},{"Different message"})
        self.assertEqual(self.server.read,[])

    def test_pending_badge_expires_after_last_option(self):
        ident=self.store.ingest(message(1,"Two dates","Choose one"),ACCOUNT)
        self.store.apply(ident,result("proposal",options=["2027-01-08T10:00","2027-01-10"]),when="2027-01-07T09:00")
        self.store.opened(ident)
        with patch("storage.now_local",return_value="2027-01-10T23:59"):
            snap=self.store.snapshot()
            self.assertEqual(snap["pendingUntil"],"2027-01-10T23:59")
            self.assertEqual(snap["mail"][0]["state"],"pending")
        with patch("storage.now_local",return_value="2027-01-11T00:00"):
            snap=self.store.snapshot()
            self.assertEqual(snap["pendingUntil"],"")
            self.assertEqual(snap["mail"][0]["state"],"notice")
    def test_idle_enters_wakes_and_leaves(self):
        stop=threading.Event()
        actions=[]
        class Idle:
            tagged_commands={b"A":None}
            untagged_responses={}
            sock=type("Sock",(),{"pending":lambda s:1})()
            def _new_tag(self):return b"A"
            def send(self,b):actions.append(b)
            def _get_response(self):
                if actions==[b"A IDLE\r\n"]:return None
                self.untagged_responses["EXISTS"]=[b"1"]
            def _get_tagged_response(self,tag):pass
        def arrival():
            actions.append("arrival");stop.set()
        IdleConnection.listen(Idle(),arrival,stop,lambda:actions.append("ready"))
        self.assertEqual(actions,[b"A IDLE\r\n","ready","arrival",b"DONE\r\n"])

if __name__=="__main__":unittest.main()
