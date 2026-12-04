"""Unzip into an unrelated directory and exercise the real launcher without installed Python on PATH."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def main():
    with tempfile.TemporaryDirectory(prefix="UniMail-transfer-") as temp:
        stage=Path(temp)
        release=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"dist/UniMail-Windows-x64.zip"
        with zipfile.ZipFile(release) as z:
            assert not any(n.lower().endswith((".pdf",".sqlite",".eml",".ics")) for n in z.namelist())
            z.extractall(stage)
        package=stage/"UniMail"
        profile=stage/"local-data"
        profile.mkdir()
        python=package/"runtime/python.exe"
        env=os.environ.copy()
        env["PATH"]=os.environ["SystemRoot"]+"\\System32"
        env.pop("PYTHONPATH",None)
        env.pop("PYTHONHOME",None)
        nodejs=os.environ["UNIMAIL_TEST_NODE"]
        subprocess.run([str(python),"-B",str(ROOT/"tests/seed_preview.py"),str(profile)],cwd=stage,env=env,check=True)
        subprocess.run([str(package/"UniMail.exe"),"--headless","--data-dir",str(profile)],cwd=stage,env=env,check=True,timeout=10)
        session=profile/"session.json"
        for _ in range(120):
            if session.exists():
                break
            time.sleep(.1)
        if not session.exists():
            raise RuntimeError("The packaged EXE did not open a local session")
        url=json.loads(session.read_text())["url"]
        try:
            subprocess.run([nodejs,str(ROOT/"tests/ui_smoke.cjs"),str(session),str(stage)],env=env,check=True,timeout=120)
        finally:
            host,token=url.split("#")
            req=urllib.request.Request(host+"api/quit",data=b"{}",headers={"X-UniMail":token})
            try:
                urllib.request.urlopen(req,timeout=3).close()
            except OSError:
                pass
            for _ in range(60):
                if not session.exists():
                    break
                time.sleep(.1)
            time.sleep(.5)
    print("Portable EXE, isolated runtime, calendar workflow and backup UI passed.")

if __name__=="__main__":
    main()
