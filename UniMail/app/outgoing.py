"""Local drafts and explicit, crash-aware SMTP submission."""
import json
import mimetypes
import re
import smtplib
import ssl
import uuid
from contextlib import closing
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from urllib.parse import unquote

from analysis import ServiceError, now_local
from mailparse import attachment_data, files, parse_mime, readable_mail

SCHEMA = """
CREATE TABLE IF NOT EXISTS outgoing(
 id TEXT PRIMARY KEY, account TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL,
 updated TEXT NOT NULL, mid TEXT NOT NULL, raw BLOB, rev INTEGER NOT NULL DEFAULT 0,
 editor TEXT NOT NULL DEFAULT '', serial INTEGER NOT NULL DEFAULT 0, problem TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS out_files(
 id TEXT PRIMARY KEY, draft TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, content BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS draft_files ON out_files(draft);
CREATE TABLE IF NOT EXISTS remote_mail(mail_id INTEGER PRIMARY KEY, validity TEXT NOT NULL DEFAULT '',
 uid TEXT NOT NULL DEFAULT '', opened TEXT NOT NULL DEFAULT '');
"""
EDITABLE = ("to","cc","bcc","subject","body")

def parsed_addresses(value):
    if not value.strip():
        return []
    if any(c in value for c in "\r\n"):
        raise ValueError("invalid_address")
    header=EmailMessage(policy=policy.default)
    try:
        header["To"]=value
        field=header["To"]
        if field.defects or any(not a.username or not a.domain for a in field.addresses):
            raise ValueError("invalid_address")
        addresses=[a.addr_spec for a in field.addresses]
        if not addresses:
            raise ValueError("invalid_address")
        return addresses
    except (IndexError,TypeError):
        raise ValueError("invalid_address") from None

def addresses(msg, key):
    return [address for _,address in getaddresses([str(h) for h in msg.get_all(key,[])]) if address]

def unique(items, excluded=()):
    seen={a.casefold() for a in excluded}
    out=[]
    for a in items:
        if a.casefold() not in seen:
            seen.add(a.casefold())
            out.append(a)
    return out

def reply_fields(raw, mode, account):
    msg=parse_mime(raw)
    mail=readable_mail(raw)
    subject=mail["subject"]
    lists=re.findall(r"mailto:([^?>,\s]+)",str(msg.get("List-Post","")),re.I)
    lists=[unquote(a) for a in lists]+addresses(msg,"X-BeenThere")
    to,cc=[],[]
    if mode!="forward":
        to=addresses(msg,"Reply-To") or addresses(msg,"From")
        if msg.get("List-Id") and not lists:
            # Only identify a target positively associated with the list.
            lists=[a for a in to if a.lower() in [x.lower() for x in addresses(msg,"To")]]
        if mode=="replyall":
            to=unique(to+addresses(msg,"To"),[account])
            cc=unique(addresses(msg,"Cc"),to+[account])
    prefix="Fwd: " if mode=="forward" else "Re: "
    if not re.match(r"^(?:fwd?|wg):" if mode=="forward" else r"^(?:re|aw):",subject,re.I):
        subject=prefix+subject
    quote="\n".join("> "+s for s in mail["body"].splitlines())
    body="\n\n"+mail["received"]+" · "+mail["sender"]+"\n"+quote
    return {"to":", ".join(to),"cc":", ".join(cc),"bcc":"","subject":subject,"body":body,
            "refs":[] if mode=="forward" else [x for x in mail["references"]+[mail["mid"]] if re.fullmatch(r"<[^<>\s]+>",x)][-24:],
            "lists":unique(lists)}

class Outbox:
    def __init__(self,store):
        self.store=store

    def recover(self):
        with self.store.db(True) as db:
            db.execute("UPDATE outgoing SET state='unknown',problem='delivery_unknown' WHERE state='transmitting'")
            db.execute("UPDATE outgoing SET state='draft' WHERE state='preparing'")

    def create(self,mode="new",source=None):
        account=self.store.prefs().get("account","")
        fields={k:"" for k in EDITABLE}
        fields.update(refs=[],lists=[])
        attachments=[]
        if mode!="new":
            if mode not in ("reply","replyall","forward"):
                raise ValueError("invalid_input")
            row=self.store.original(int(source))
            account=row["account"] or account
            fields=reply_fields(row["raw"],mode,account)
            if mode=="forward":
                for p in files(parse_mime(row["raw"])):
                    attachments.append((p.get_filename() or "attachment",p.get_content_type(),attachment_data(p)))
        ident=uuid.uuid4().hex
        with self.store.db(True) as db:
            db.execute("INSERT INTO outgoing(id,account,payload,state,updated,mid) VALUES(?,?,?,'draft',?,?)",
                       (ident,account,json.dumps(fields),now_local(),make_msgid(domain="unimail.local")))
            for name,mime,blob in attachments:
                self._attach(db,ident,name,mime,blob)
        return self.detail(ident)

    def summaries(self):
        with self.store.db() as db:
            return [dict(r) for r in db.execute("""SELECT id,state,updated,problem,
              json_extract(payload,'$.subject') subject,json_extract(payload,'$.to') recipient
              FROM outgoing ORDER BY updated DESC,rowid DESC""")]

    def _row(self,db,ident):
        row=db.execute("SELECT * FROM outgoing WHERE id=?",(ident,)).fetchone()
        if not row:
            raise ValueError("missing")
        return row

    def detail(self,ident):
        with self.store.db() as db:
            r=self._row(db,ident)
            attachments=[dict(f) for f in db.execute("SELECT id,name,length(content) size FROM out_files WHERE draft=? ORDER BY rowid",(ident,))]
            return {k:r[k] for k in ("id","account","state","updated","rev","problem")}|json.loads(r["payload"])|{"files":attachments}

    def save(self,d):
        with self.store.db(True) as db:
            r=self._row(db,d["id"])
            if r["state"]!="draft":
                raise ValueError("draft_locked")
            editor=str(d["editor"])
            serial=int(d["serial"])
            if r["editor"]==editor and serial<=r["serial"]:
                return r["rev"]
            if int(d["rev"])!=r["rev"] and r["editor"]!=editor:
                raise ValueError("draft_conflict")
            payload=json.loads(r["payload"])
            for k in EDITABLE:
                payload[k]=str(d[k])
            db.execute("UPDATE outgoing SET payload=?,updated=?,editor=?,serial=?,rev=rev+1 WHERE id=?",
                       (json.dumps(payload),now_local(),editor,serial,d["id"]))
            return r["rev"]+1

    def _attach(self,db,ident,name,mime,blob):
        used=db.execute("SELECT coalesce(sum(length(content)),0) FROM out_files WHERE draft=?",(ident,)).fetchone()[0]
        if used+len(blob)>20*1024*1024:
            raise ValueError("too_large")
        db.execute("INSERT INTO out_files VALUES(?,?,?,?,?)",(uuid.uuid4().hex,ident,name,mime,blob))

    def attachment(self,ident,name,blob):
        name=name.replace("\\","/").rsplit("/",1)[-1]
        if not name or any(ord(c)<32 for c in name):
            raise ValueError("invalid_input")
        with self.store.db(True) as db:
            if self._row(db,ident)["state"]!="draft":
                raise ValueError("draft_locked")
            self._attach(db,ident,name,mimetypes.guess_type(name)[0] or "application/octet-stream",blob)

    def remove_file(self,ident,file):
        with self.store.db(True) as db:
            if self._row(db,ident)["state"]!="draft":
                raise ValueError("draft_locked")
            db.execute("DELETE FROM out_files WHERE draft=? AND id=?",(ident,file))

    def discard(self,ident):
        with self.store.db(True) as db:
            if self._row(db,ident)["state"]!="draft":
                raise ValueError("draft_locked")
            db.execute("DELETE FROM out_files WHERE draft=?",(ident,))
            db.execute("DELETE FROM outgoing WHERE id=?",(ident,))

    def status(self,ident,state,problem=""):
        with self.store.db(True) as db:
            db.execute("UPDATE outgoing SET state=?,problem=?,updated=? WHERE id=?",(state,problem,now_local(),ident))

    def unlock(self,ident):
        with self.store.db(True) as db:
            db.execute("UPDATE outgoing SET state='draft',problem='',mid=?,rev=rev+1 WHERE id=? AND state='unknown'",
                       (make_msgid(domain="unimail.local"),ident))

    def prepare(self,ident,account,rev):
        with self.store.db(True) as db:
            row=self._row(db,ident)
            if row["state"]!="draft" or row["rev"]!=rev:
                raise ValueError("draft_conflict")
            if not account or (row["account"] and row["account"]!=account):
                raise ValueError("sender_mismatch")
            f=json.loads(row["payload"])
            recipients=unique([a for k in ("to","cc","bcc") for a in parsed_addresses(f[k])])
            if not recipients:
                raise ValueError("invalid_address")
            international=any(not a.isascii() for a in recipients)
            msg=EmailMessage(policy=policy.SMTPUTF8 if international else policy.SMTP)
            msg["From"]=account
            for key in ("to","cc","bcc"):
                if f[key]:
                    msg[key]=f[key]
            if "\n" in f["subject"] or "\r" in f["subject"]:
                raise ValueError("invalid_input")
            msg["Subject"]=f["subject"]
            msg["Message-ID"]=row["mid"]
            msg["Date"]=formatdate(localtime=True)
            if f["refs"]:
                msg["In-Reply-To"]=f["refs"][-1]
                msg["References"]=" ".join(f["refs"])
            msg.set_content(f["body"],cte="quoted-printable")
            for file in db.execute("SELECT * FROM out_files WHERE draft=? ORDER BY rowid",(ident,)):
                major,minor=file["mime"].split("/",1)
                msg.add_attachment(file["content"],maintype=major,subtype=minor,filename=file["name"])
            archive=msg.as_bytes()
            if len(archive)>20*1024*1024:
                raise ValueError("too_large")
            del msg["Bcc"]
            wire=msg.as_bytes()
            db.execute("UPDATE outgoing SET account=?,raw=?,state='preparing',problem='' WHERE id=?",(account,archive,ident))
            return recipients,wire

    def submit(self,ident,account,password,rev,connector=None):
        if not password or not account:
            raise ServiceError("needs_mail")
        recipients,wire=self.prepare(ident,account,rev)
        sending=False
        accepted=False
        try:
            with closing((connector or smtplib.SMTP_SSL)("smtp.uni-stuttgart.de",465,
                         context=ssl.create_default_context(),timeout=30)) as smtp:
                smtp.login(account.split("@")[0],password)
                options=[]
                if any(not addr.isascii() for addr in recipients):
                    if not smtp.has_extn("smtputf8"):
                        raise ServiceError("smtp_utf")
                    options=["SMTPUTF8"]
                if smtp.mail(account,options)[0]!=250:
                    raise ServiceError("smtp_sender")
                for addr in recipients:
                    if smtp.rcpt(addr)[0] not in (250,251,252):
                        # No DATA was issued. Closing aborts all previously accepted RCPTs.
                        raise ServiceError("smtp_recipient")
                self.status(ident,"transmitting")
                sending=True
                code,_=smtp.data(wire)
                if code!=250:
                    raise ServiceError("smtp_rejected")
                self.status(ident,"copy_pending")
                accepted=True
        except (smtplib.SMTPAuthenticationError,smtplib.SMTPDataError,ServiceError) as e:
            code=e.code if isinstance(e,ServiceError) else "smtp_auth" if isinstance(e,smtplib.SMTPAuthenticationError) else "smtp_rejected"
            self.status(ident,"draft",code)
            raise ServiceError(code) from None
        except (OSError,smtplib.SMTPException,ValueError):
            if accepted:
                return
            code="delivery_unknown" if sending else "smtp_network"
            self.status(ident,"unknown" if sending else "draft",code)
            raise ServiceError(code) from None

def sent_mailbox(conn):
    tag,lines=conn.list()
    if tag!="OK":
        raise ServiceError("sent_folder")
    candidates=[]
    for line in lines:
        if not isinstance(line,bytes):
            continue
        m=re.match(rb'\(([^)]*)\)\s+(?:"(?:\\.|[^"])*"|NIL)\s+(.+)$',line)
        if not m or b"\\noselect" in m[1].lower().split():
            continue
        box=m[2].strip()
        name=box.strip(b'"').lower()
        if b"\\sent" in m[1].lower().split():
            return box
        if name in (b"sent items",b"sent",b"gesendete elemente",b"gesendet",b"sent messages"):
            candidates.append(box)
    if len(candidates)!=1:
        raise ServiceError("sent_folder")
    return candidates[0]

def find_message(conn,mid):
    if not re.fullmatch(r'<[^"\s\\<>]+>',mid) or not mid.isascii():
        return []
    tag,data=conn.uid("search",None,"HEADER","Message-ID",'"'+mid+'"')
    if tag!="OK":
        raise ServiceError("imap_search")
    found=[]
    for uid in (data[0] or b"").split():
        tag,parts=conn.uid("fetch",uid,"(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        if tag!="OK":
            raise ServiceError("imap_fetch")
        for p in parts:
            if isinstance(p,tuple) and str(parse_mime(p[1]).get("Message-ID","")).strip()==mid:
                found.append(uid)
                break
    return found

def sync_sent(outbox,ident,conn):
    with outbox.store.db() as db:
        row=outbox._row(db,ident)
    if row["state"] not in ("unknown","copy_pending"):
        return
    folder=sent_mailbox(conn)
    if conn.select(folder,readonly=True)[0]!="OK":
        raise ServiceError("sent_folder")
    present=find_message(conn,row["mid"])
    if not present and row["state"]=="unknown":
        raise ServiceError("delivery_unknown")
    if not present and conn.append(folder,r"(\Seen)",None,row["raw"])[0]!="OK":
        raise ServiceError("sent_folder")
    outbox.status(ident,"sent")
