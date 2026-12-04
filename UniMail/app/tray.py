"""Windows shell tray bridge with no browser or network requirement."""
import base64
import subprocess
import threading
from pathlib import Path

class Tray:
    def __init__(self,open_app,sync,quit_app):
        self.open_app,self.sync,self.quit_app=open_app,sync,quit_app
        self.proc=None
        self.lock=threading.Lock()
        self.stopping=False

    def start(self):
        exe=Path(__file__).resolve().parents[1]/"UniMail.exe"
        self.proc=subprocess.Popen([str(exe),"--tray"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            text=True,encoding="ascii",bufsize=1,creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self.read,daemon=True,name="Tray actions").start()

    def read(self):
        for line in self.proc.stdout:
            command,*args=line.strip().split()
            if command=="open":
                self.open_app("")
            elif command=="mail" and args and args[0].isdigit():
                self.open_app("?mail="+args[0])
            elif command=="sync":
                self.sync()
            elif command=="quit":
                self.quit_app()
                break
        if not self.stopping:
            self.quit_app()

    def send(self,line):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.stdin.write(line+"\n")
                    self.proc.stdin.flush()
                except (BrokenPipeError,OSError):
                    pass

    def language(self,lang):
        self.send("lang "+lang)

    def notify(self,ident,title,body):
        def encode(s):
            return base64.b64encode((s or "UniMail").encode("utf-8")).decode("ascii")
        self.send("new "+str(ident)+" "+encode(title[:60])+" "+encode(body[:240]))

    def stop(self):
        self.stopping=True
        self.send("quit")
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
