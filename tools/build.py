"""Build a relocatable Windows x64 release from a 64-bit CPython 3.12 installation."""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from importlib.metadata import distribution
from pathlib import Path
from PIL import Image,ImageDraw
import tzdata

ROOT=Path(__file__).resolve().parents[1]
APP_SOURCE=ROOT/"UniMail"
DIST=ROOT/"dist"

def build_runtime(runtime):
    source=Path(sys.base_prefix)
    if sys.version_info[:2]!=(3,12) or sys.maxsize<2**32 or os.name!="nt":
        raise RuntimeError("Build with Windows x64 CPython 3.12")
    runtime.mkdir()
    for name in ("python.exe","pythonw.exe","python312.dll","python3.dll","vcruntime140.dll","LICENSE.txt"):
        shutil.copy2(source/name,runtime/name)
    if (source/"vcruntime140_1.dll").exists():
        shutil.copy2(source/"vcruntime140_1.dll",runtime)
    dlls=runtime/"DLLs"
    dlls.mkdir(exist_ok=True)
    names=("_socket.pyd","_sqlite3.pyd","_ssl.pyd","_hashlib.pyd","_ctypes.pyd","_zoneinfo.pyd","_bz2.pyd",
           "_lzma.pyd","_decimal.pyd","_queue.pyd","_overlapped.pyd","_multiprocessing.pyd","_elementtree.pyd",
           "unicodedata.pyd","pyexpat.pyd","select.pyd","libffi-8.dll","sqlite3.dll")
    for name in names:
        shutil.copy2(source/"DLLs"/name,dlls/name)
    for pattern in ("libcrypto-3*.dll","libssl-3*.dll","zlib1.dll","_uuid.pyd"):
        for binary in (source/"DLLs").glob(pattern):
            shutil.copy2(binary,dlls)
    lib=source/"Lib"
    with zipfile.ZipFile(runtime/"python312.zip","w",zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        excluded={"site-packages","test","tests","idlelib","tkinter","turtledemo","venv","ensurepip","lib2to3","pydoc_data","__pycache__"}
        for path,dirs,files in os.walk(lib):
            dirs[:]=[d for d in dirs if d not in excluded]
            for f in files:
                if f.endswith(".py") and f not in ("sitecustomize.py","usercustomize.py"):
                    p=Path(path)/f
                    z.write(p,p.relative_to(lib))
    shutil.copytree(Path(tzdata.__file__).parent,runtime/"Lib/tzdata",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    # Some CPython distributions reference this public CA policy beside ssl.py.
    # Only the named policy belongs in the runtime.
    shutil.copy2(lib/"ssl.py",runtime/"Lib/ssl.py")
    policy=lib/"codex-rejected-cas.pem"
    if policy.is_file() and policy.name in (lib/"ssl.py").read_text(encoding="utf-8"):
        if b"PRIVATE KEY" in policy.read_bytes():
            raise ValueError("Unexpected private key in the Python distribution's CA policy")
        shutil.copy2(policy,runtime/"Lib")
    tz_dist=distribution("tzdata")
    for item in tz_dist.files or ():
        if ".dist-info" in item.parts[0] and any(p.lower().startswith("license") for p in item.parts[1:]):
            target=runtime/"tzdata-licenses"/Path(*item.parts[1:])
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(tz_dist.locate_file(item),target)
    (runtime/"python312._pth").write_text("Lib\npython312.zip\n.\nDLLs\n../app\n",encoding="ascii")

def build_launcher(app):
    csc=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory() as temp:
        icon=Path(temp)/"calendar.ico"
        img=Image.new("RGBA",(192,192))
        d=ImageDraw.Draw(img)
        d.rounded_rectangle((2,2,190,190),radius=42,fill="#23465e")
        d.rounded_rectangle((42,53,150,149),radius=14,outline="white",width=9)
        for coords in ((68,40,68,67),(124,40,124,67),(46,84,146,84),(66,105,87,105),(66,126,107,126)):
            d.line(coords,fill="white",width=9)
        img.save(icon,sizes=[(16,16),(32,32),(48,48),(128,128)])
        subprocess.run([str(csc),"/nologo","/utf8output","/codepage:65001","/optimize+","/target:winexe",
                        "/r:System.Windows.Forms.dll","/r:System.Drawing.dll","/win32icon:"+str(icon),
                        "/out:"+str(app/"UniMail.exe"),str(ROOT/"tools/Launcher.cs"),str(ROOT/"tools/Tray.cs")],check=True)

def build():
    DIST.mkdir(exist_ok=True)
    output=DIST/"UniMail-Windows-x64.zip"
    with tempfile.TemporaryDirectory(dir=DIST) as folder:
        stage=Path(folder)
        app=stage/"UniMail"
        (app/"app/ui").mkdir(parents=True)
        for source in (APP_SOURCE/"app").glob("*.py"):
            shutil.copy2(source,app/"app")
        for source in (APP_SOURCE/"app/ui").iterdir():
            if source.suffix in (".html",".js",".css",".svg"):
                shutil.copy2(source,app/"app/ui")
        shutil.copy2(APP_SOURCE/"START-HERE.txt",app)
        build_runtime(app/"runtime")
        build_launcher(app)
        archive=stage/output.name
        with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for path in sorted(app.rglob("*")):
                if path.is_file():
                    z.write(path,path.relative_to(stage))
        archive.replace(output)
    print(output.name,output.stat().st_size,"bytes")

if __name__=="__main__":
    build()
