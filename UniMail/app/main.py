"""Loopback-only desktop application host. The UI never receives saved credentials."""
import argparse
import ctypes
import hmac
import json
import mimetypes
import msvcrt
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote,urlsplit,unquote
from urllib.request import Request, urlopen
from contextlib import ExitStack

from analysis import ServiceError, now_local
from mailparse import readable_mail,parse_mime,files,attachment_data
from storage import Store
from sync import Worker
from vault import Vault
from outgoing import Outbox
from background import PushMonitor, MailWrites
from tray import Tray
from app_window import AppWindow

STATIC=Path(__file__).parent/"ui"
def open_window(url):
    """Launch the desktop app window, or a tab in the default browser."""
    edge=Path(os.environ.get("ProgramFiles(x86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
    if edge.is_file():
        try:
            subprocess.Popen([str(edge),"--app="+url],close_fds=True)
            return "app"
        except OSError:
            pass
    webbrowser.open(url)
    return "tab"

class App:
    def __init__(self,home):
        self.home=home
        self.store=Store(home/"calendar.sqlite")
        self.vault=Vault(home)
        self.worker=Worker(self.store,self.vault)
        self.outbox=Outbox(self.store)
        self.outbox.recover()
        self.writes=MailWrites(self.outbox,self.vault)
        self.incoming=threading.Event()
        self.monitor=PushMonitor(self.store,self.vault,self.incoming.set)
        self.submit_lock=threading.Lock()
        self.tray=None
        self.window=None
        self.token=secrets.token_urlsafe(36)
        self.tick=time.monotonic()
        self.pulse_event=threading.Event()
        self.server=None
        self.next_sync=0

    def notify(self,ids):
        if not self.tray:
            return
        lang=self.store.prefs().get("language","zh")
        if len(ids)==1:
            row=self.store.original(ids[0])
            self.tray.notify(ids[0],row["sender"],row["subject"])
        else:
            fmt={"zh":"收到 {} 封新邮件","en":"{} new messages","de":"{} neue Nachrichten"}
            self.tray.notify(0,"UniMail",fmt[lang].format(len(ids)))

    def snapshot(self):
        prefs=self.store.prefs()
        account=prefs.get("account","")
        settings={"account":account,"language":prefs.get("language","zh"),"days":prefs.get("days","30"),
                  "last_sync":prefs.get("last_sync",""),"has_key":False,"has_password":False}
        try:
            settings.update(has_key=bool(self.vault.get("openai")),has_password=bool(account and self.vault.get("imap/"+account)))
        except ValueError:
            settings["vault_error"]=True
        version=self.store.revision
        return self.store.snapshot()|{"outgoing":self.outbox.summaries(),"settings":settings,"worker":self.worker.status.copy(),
                                      "writeError":self.writes.error,"push":self.monitor.mode,"revision":version}

    def save(self,data):
        old=self.store.prefs()
        account=str(data.get("account",old.get("account",""))).strip().lower()
        if account and not re.fullmatch(r"[a-z0-9._+-]+@(?:stud\.)?uni-stuttgart\.de",account):
            raise ValueError("invalid_account")
        try:
            days=int(data.get("days",old.get("days",30)))
        except (ValueError,TypeError):
            raise ValueError("invalid_days") from None
        language=data.get("language",old.get("language","zh"))
        if language not in ("zh","en","de") or not 1<=days<=3650:
            raise ValueError("invalid_days")
        if data.get("password") and not account:
            raise ValueError("invalid_account")
        if account:
            self.vault.set("imap/"+account,data.get("password",""))
        self.vault.set("openai",data.get("key","").strip())
        self.store.settings({"account":account,"days":str(days),"language":language})
        if self.tray:
            self.tray.language(language)
        if account!=old.get("account","") or data.get("password") or data.get("key"):
            self.next_sync=0
            self.monitor.changed.set()
            self.writes.wake.set()
            self.incoming.set()

    def schedule(self):
        analyze_later=False
        while not self.pulse_event.is_set():
            now=time.monotonic()
            wake=self.incoming.is_set()
            self.incoming.clear()
            if wake or now>=self.next_sync:
                self.next_sync=now+600
                prefs=self.store.prefs()
                if prefs.get("account"):
                    try:
                        if self.worker.status["busy"]:
                            self.worker.receive(prefs["account"],prefs)
                            analyze_later=True
                        else:
                            self.worker.begin("sync")
                    except (ServiceError,ValueError):
                        self.next_sync=now+5
            elif analyze_later and not self.worker.status["busy"]:
                try:
                    self.worker.begin("queue")
                    analyze_later=False
                except ServiceError:
                    pass
            self.incoming.wait(min(3 if analyze_later else 600,max(0,self.next_sync-time.monotonic())))

    def shutdown(self):
        if self.window:
            self.window.stop()
        self.worker.stopping=True
        self.monitor.stop()
        self.writes.stopped=True
        self.writes.wake.set()
        self.pulse_event.set()
        self.incoming.set()
        if self.server:
            threading.Thread(target=self.server.shutdown,daemon=True).start()

class Handler(BaseHTTPRequestHandler):
    server_version="UniMail"
    def log_message(self,*args):
        pass

    @property
    def app(self):
        return self.server.app

    def reply(self,status,data=b"",mime="application/json; charset=utf-8",name=""):
        if isinstance(data,(dict,list)):
            data=json.dumps(data,ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if name:
            self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(name,safe=""))
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def valid_host(self):
        host="127.0.0.1:"+str(self.server.server_address[1])
        return self.headers.get("Host")==host and self.headers.get("Origin","http://"+host)=="http://"+host

    def do_GET(self):
        if not self.valid_host():
            self.reply(403)
            return
        path=urlsplit(self.path).path
        if path==self.app.window.desktop_path:
            path="/"
        if path not in ("/","/app.js","/styles.css","/locale.js","/calendar.js","/mailbox.js","/compose.js","/settings.js","/details.js","/icon.svg"):
            self.reply(404)
            return
        file=STATIC/("index.html" if path=="/" else path[1:])
        mime={".html":"text/html",".css":"text/css",".js":"application/javascript",".svg":"image/svg+xml"}[file.suffix]
        self.reply(200,file.read_bytes(),mime+"; charset=utf-8")

    def do_POST(self):
        if not self.valid_host() or not hmac.compare_digest(self.headers.get("X-UniMail",""),self.app.token):
            self.reply(403)
            return
        self.app.tick=time.monotonic()
        try:
            size=int(self.headers.get("Content-Length","0"))
            limit=768*1024*1024 if self.path=="/api/restore" else 20*1024*1024 if self.path in ("/api/out-file","/api/out-save") else 128*1024
            if size<0 or size>limit:
                self.reply(413,{"error":"too_large"})
                return
            raw=self.rfile.read(size)
            if self.path=="/api/out-file":
                self.app.outbox.attachment(self.headers["X-Draft"],unquote(self.headers["X-Filename"]),raw)
                self.reply(200,{"ok":True})
                return
            if self.path=="/api/restore":
                with ExitStack() as locks:
                    for lock in (self.app.submit_lock,self.app.worker.lock,self.app.worker.fetch_lock,self.app.writes.lock):
                        if not lock.acquire(False):
                            raise ServiceError("busy")
                        locks.callback(lock.release)
                    self.app.store.restore(raw)
                self.app.monitor.changed.set()
                self.app.incoming.set()
                self.app.writes.wake.set()
                self.reply(200,{"ok":True})
                return
            data=json.loads(raw or b"{}")
            self.dispatch(self.path,data)
        except (BrokenPipeError,ConnectionResetError):
            return
        except (ValueError,ServiceError,KeyError,IndexError) as e:
            code=e.args[0] if e.args and isinstance(e.args[0],str) and re.fullmatch("[a-z_]+",e.args[0]) else "invalid_input"
            self.reply(400,{"error":code})
        except Exception:
            self.reply(500,{"error":"internal_error"})

    def dispatch(self,path,d):
        a=self.app
        s=a.store
        if path=="/api/pulse":
            self.reply(200,a.window.pulse(d["window"],d.get("desktop",0),d.get("focused",False)))
            return
        elif path=="/api/window-closed":
            a.window.closed(d["window"],d.get("desktop",0))
        elif path=="/api/activate":
            a.window.activate()
        elif path=="/api/state":
            self.reply(200,a.snapshot())
            return
        elif path=="/api/status":
            self.reply(200,{"revision":s.revision,"minute":now_local(),"worker":a.worker.status.copy(),"writeError":a.writes.error,"push":a.monitor.mode})
            return
        elif path=="/api/detail":
            m=readable_mail(s.original(int(d["id"]))["raw"])
            self.reply(200,m)
            return
        elif path=="/api/opened":
            s.opened(int(d["id"]))
            a.writes.wake.set()
        elif path=="/api/out-new":
            self.reply(200,a.outbox.create(d.get("mode","new"),d.get("source")))
            return
        elif path=="/api/out-detail":
            self.reply(200,a.outbox.detail(d["id"]))
            return
        elif path=="/api/out-save":
            self.reply(200,{"rev":a.outbox.save(d)})
            return
        elif path=="/api/out-remove-file":
            a.outbox.remove_file(d["id"],d["file"])
        elif path=="/api/out-file-download":
            with s.db() as db:
                f=db.execute("SELECT name,content FROM out_files WHERE id=? AND draft=?",(d["file"],d["id"])).fetchone()
            if not f:
                raise ValueError("missing")
            self.reply(200,f["content"],"application/octet-stream",f["name"])
            return
        elif path=="/api/out-discard":
            a.outbox.discard(d["id"])
        elif path=="/api/out-send":
            if not a.submit_lock.acquire(False):
                raise ServiceError("busy")
            try:
                account=s.prefs().get("account","")
                a.outbox.submit(d["id"],account,a.vault.get("imap/"+account),int(d["rev"]))
                a.writes.wake.set()
            finally:
                a.submit_lock.release()
        elif path=="/api/out-check":
            a.writes.reconcile(d["id"])
        elif path=="/api/out-unlock":
            with a.writes.lock:
                a.outbox.unlock(d["id"])
        elif path in ("/api/original","/api/attachment"):
            raw=s.original(int(d["id"]))["raw"]
            if path=="/api/original":
                self.reply(200,raw,"application/octet-stream","original.eml")
            else:
                index=int(d["index"])
                if index<0:
                    raise ValueError("missing")
                p=files(parse_mime(raw))[index]
                self.reply(200,attachment_data(p),"application/octet-stream",p.get_filename() or "event.ics")
            return
        elif path=="/api/settings":
            if a.worker.status["busy"] and set(d)-{"language"}:
                raise ServiceError("busy")
            a.save(d)
        elif path in ("/api/sync","/api/testmail","/api/testai"):
            a.next_sync=time.monotonic()+600
            a.worker.begin(path.split("/")[-1])
        elif path=="/api/retry":
            a.worker.begin("retry",int(d["id"]))
        elif path=="/api/decision":
            if d.get("action") not in ("add","dismiss"):
                raise ValueError("invalid_input")
            s.decide(int(d["id"]),d["action"],d.get("start",""))
        elif path=="/api/event":
            self.reply(200,{"id":s.edit(d)})
            return
        elif path=="/api/delete":
            s.delete_event(d["id"])
        elif path=="/api/backup":
            self.reply(200,s.backup(),"application/zip","UniMail-backup.zip")
            return
        elif path=="/api/quit":
            a.shutdown()
        else:
            self.reply(404)
            return
        self.reply(200,{"ok":True})

def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("--data-dir",type=Path,default=Path(os.environ["LOCALAPPDATA"])/"UniMail Calendar")
    parser.add_argument("--headless",action="store_true")
    args=parser.parse_args()
    args.data_dir.mkdir(parents=True,exist_ok=True)
    session=args.data_dir/"session.json"
    with (args.data_dir/"running.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            for _ in range(20):
                try:
                    url=json.loads(session.read_text())["url"]
                    if not args.headless:
                        base,token=url.split("#",1)
                        request=Request(base+"api/activate",data=b"{}",headers={"X-UniMail":token})
                        with urlopen(request,timeout=2):
                            pass
                    return
                except (OSError,ValueError,KeyError):
                    time.sleep(.15)
            return
        app=App(args.data_dir)
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        server.app=app
        app.server=server
        url="http://127.0.0.1:"+str(server.server_address[1])+"/#"+app.token
        app.window=AppWindow(url,open_window)
        tmp=session.with_suffix(".tmp")
        tmp.write_text(json.dumps({"url":url}),encoding="ascii")
        tmp.replace(session)
        try:
            if not args.headless:
                app.tray=Tray(app.window.activate,app.incoming.set,app.shutdown)
                app.tray.start()
                app.tray.language(app.store.prefs().get("language","zh"))
                app.worker.on_new=app.notify
            app.writes.start()
            app.monitor.start()
            threading.Thread(target=app.schedule,daemon=True).start()
            if not args.headless:
                app.window.activate()
            server.serve_forever(poll_interval=.25)
        finally:
            app.window.stop()
            app.pulse_event.set()
            if app.tray:
                app.tray.stop()
            server.server_close()
            session.unlink(missing_ok=True)

if __name__=="__main__":
    try:
        run()
    except Exception as exc:
        if "--headless" in sys.argv:
            raise
        ctypes.windll.user32.MessageBoxW(0,"UniMail could not start.\n"+str(exc),"UniMail Calendar",16)
