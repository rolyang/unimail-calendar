"""Per-user credentials kept outside the calendar database and backups."""
import ctypes as ct
import hashlib
import os
from ctypes import wintypes as w
from pathlib import Path

class Credential(ct.Structure):
    _fields_=[("Flags",w.DWORD),("Type",w.DWORD),("TargetName",w.LPWSTR),
              ("Comment",w.LPWSTR),("LastWritten",w.FILETIME),("CredentialBlobSize",w.DWORD),
              ("CredentialBlob",ct.POINTER(ct.c_ubyte)),("Persist",w.DWORD),
              ("AttributeCount",w.DWORD),("Attributes",ct.c_void_p),("TargetAlias",w.LPWSTR),("UserName",w.LPWSTR)]

def _api():
    lib=ct.WinDLL("Advapi32.dll",use_last_error=True)
    lib.CredWriteW.argtypes=[ct.POINTER(Credential),w.DWORD]
    lib.CredReadW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ct.POINTER(ct.POINTER(Credential))]
    lib.CredFree.argtypes=[ct.c_void_p]
    lib.CredDeleteW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD]
    return lib

class Vault:
    def __init__(self,home):
        default_home=Path(os.environ["LOCALAPPDATA"])/"UniMail Calendar"
        self.prefix="UniMail-Calendar/"
        if home.resolve()!=default_home.resolve():
            path=os.path.normcase(str(home.resolve()))
            profile=hashlib.sha256(path.encode("utf-8")).hexdigest()
            self.prefix="UniMail-Calendar-Profile/"+profile+"/"

    def get(self,name):
        lib=_api()
        ptr=ct.POINTER(Credential)()
        if not lib.CredReadW(self.prefix+name,1,0,ct.byref(ptr)):
            if ct.get_last_error() in (1168,1312):
                return ""
            raise ValueError("vault_error")
        try:
            return ct.string_at(ptr.contents.CredentialBlob,ptr.contents.CredentialBlobSize).decode("utf-16-le")
        finally:
            lib.CredFree(ptr)

    def set(self,name,value):
        if not value:
            return
        data=value.encode("utf-16-le")
        blob=(ct.c_ubyte*len(data)).from_buffer_copy(data)
        c=Credential(Type=1,TargetName=self.prefix+name,CredentialBlobSize=len(data),
                     CredentialBlob=blob,Persist=2,UserName=name)
        if not _api().CredWriteW(ct.byref(c),0):
            raise ValueError("vault_error")
