"""Measure the packaged host and real tray, with a separate automated Edge process tree."""
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from ctypes import wintypes as w
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
class Counters(ctypes.Structure):
    _fields_=[("cb",w.DWORD),("faults",w.DWORD),("peak",ctypes.c_size_t),("ws",ctypes.c_size_t)]+[
        ("counter"+str(i),ctypes.c_size_t) for i in range(7)]

def usage(pids):
    kernel=ctypes.WinDLL("Kernel32",use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    kernel.OpenProcess.restype=w.HANDLE
    kernel.CloseHandle.argtypes=[w.HANDLE]
    kernel.GetProcessTimes.argtypes=[w.HANDLE]+[ctypes.POINTER(ctypes.c_ulonglong)]*4
    mem=ctypes.WinDLL("Psapi").GetProcessMemoryInfo
    mem.argtypes=[w.HANDLE,ctypes.POINTER(Counters),w.DWORD]
    working=0
    seconds=0
    alive=[]
    for pid in set(pids):
        handle=kernel.OpenProcess(0x410,False,pid)
        if not handle:continue
        try:
            code=w.DWORD()
            kernel.GetExitCodeProcess.argtypes=[w.HANDLE,ctypes.POINTER(w.DWORD)]
            if not kernel.GetExitCodeProcess(handle,ctypes.byref(code)) or code.value!=259:continue
            cnt=Counters(cb=ctypes.sizeof(Counters))
            assert mem(handle,ctypes.byref(cnt),cnt.cb)
            times=[ctypes.c_ulonglong() for _ in range(4)]
            assert kernel.GetProcessTimes(handle,*(ctypes.byref(x) for x in times))
            alive.append(pid)
            working+=cnt.ws
            seconds+=(times[2].value+times[3].value)/1e7
        finally:
            kernel.CloseHandle(handle)
    return working/2**20,seconds,alive

def wait_file(path,child):
    for _ in range(150):
        if path.exists():return
        if child.poll() is not None:raise RuntimeError("Probe process stopped: "+str(child.returncode))
        time.sleep(.15)
    raise RuntimeError("Timed out waiting for "+path.name)

def run(package):
    python=package/"runtime/python.exe"
    with tempfile.TemporaryDirectory(prefix="UniMail-tray-test-") as tmp:
        folder=Path(tmp)
        # The application creates its own production tray. Playwright opens the window
        # separately so closing the test cannot affect any of the user's Edge tabs.
        boot=(
            "import main,sys,pathlib;root=pathlib.Path(sys.argv[1]);"
            "orig=main.Tray.start;"
            "main.Tray.start=lambda tray:(orig(tray),(root/'tray-pid').write_text(str(tray.proc.pid)));"
            "main.open_window=lambda url:None;sys.argv=['main','--data-dir',str(root)];main.run()")
        host=subprocess.Popen([str(python),"-B","-c",boot,tmp],creationflags=subprocess.CREATE_NO_WINDOW)
        ui=None
        session=folder/"session.json"
        def request(name):
            url,key=json.loads(session.read_text())["url"].split("#")
            req=urllib.request.Request(url+"api/"+name,data=b"{}",headers={"X-UniMail":key})
            return json.load(urllib.request.urlopen(req,timeout=5))
        try:
            wait_file(folder/"tray-pid",host)
            wait_file(session,host)
            pids=[host.pid,int((folder/"tray-pid").read_text())]
            ui=subprocess.Popen([os.environ["UNIMAIL_TEST_NODE"],str(ROOT/"tests/background_ui.cjs"),tmp])
            wait_file(folder/"browser-pids.json",ui)
            browser=json.loads((folder/"browser-pids.json").read_text())
            time.sleep(2)
            front=usage(pids+browser)[0]
            (folder/"close-ui").touch()
            if ui.wait(timeout=15)!=0:raise RuntimeError("Edge UI probe failed")
            time.sleep(10)  # Previous version exited after eight seconds without a window.
            assert request("state")["settings"]["account"]==""
            back,cpu1,alive=usage(pids)
            assert len(alive)==2,alive
            start=time.monotonic()
            time.sleep(20)
            back2,cpu2,alive=usage(pids)
            duration=time.monotonic()-start
            print("Foreground total working set: %.1f MiB (%d Edge PIDs plus host and tray)"%(front,len(browser)))
            print("Background working set: %.1f to %.1f MiB (%d processes)"%(back,back2,len(alive)))
            print("Idle CPU: %.2f%% of one core over %.1f s"%(100*(cpu2-cpu1)/duration,duration))
            request("quit")
            host.wait(timeout=10)
            assert not usage(pids)[2],"Host or tray remained after exit"
            print("Closing the window kept the service available; quitting removed both processes.")
        finally:
            if host.poll() is None:
                try:request("quit");host.wait(timeout=6)
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    host.terminate();host.wait()
            if ui and ui.poll() is None:ui.terminate();ui.wait()

def menu_exit(package):
    with tempfile.TemporaryDirectory(prefix="UniMail-native-menu-") as tmp:
        folder=Path(tmp)
        helper=folder/"MenuProbe.exe"
        flag=folder/"click-quit"
        csc=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(csc),"/nologo","/target:winexe","/r:System.Windows.Forms.dll","/out:"+str(helper),
                        str(ROOT/"tests/TrayMenuProbe.cs")],check=True)
        boot="""
import main, tray, subprocess, sys, pathlib
p=pathlib.Path(sys.argv[1])
original=subprocess.Popen
def launch(args,**kw):
    child=original([sys.argv[0],str(release),str(p/'click-quit')],**kw) if args[-1]=='--tray' else original(args,**kw)
    if args[-1]=='--tray':(p/'tray-pid').write_text(str(child.pid))
    return child
release=pathlib.Path(tray.__file__).resolve().parents[1]/'UniMail.exe'
subprocess.Popen=launch
main.open_window=lambda url:None
sys.argv=[str(p/'MenuProbe.exe'),'--data-dir',str(p)]
main.run()
"""
        host=subprocess.Popen([str(package/"runtime/python.exe"),"-B","-c",boot,tmp],
                              creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait_file(folder/"tray-pid",host)
            pid=int((folder/"tray-pid").read_text())
            flag.touch()
            assert host.wait(timeout=15)==0
            assert not usage([pid])[2]
            assert not (folder/"session.json").exists()
            print("Release tray's Quit menu action stopped the host and tray.")
        finally:
            if host.poll() is None:host.terminate();host.wait()
if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(ROOT/"dist/UniMail-Windows-x64.zip") as archive:
            archive.extractall(tmp)
        package=Path(tmp)/"UniMail"
        run(package)
        menu_exit(package)
