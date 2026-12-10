"""Exercise the actual compiled EXE's corruption and traversal guards."""
import hashlib,io,struct,subprocess,tempfile
from pathlib import Path
from zipfile import ZipFile
ROOT=Path(__file__).resolve().parents[1]
folder=ROOT/'output/installer-negative';folder.mkdir(exist_ok=True)
stub=(ROOT/'output/build-installer/bootstrap.exe').read_bytes()
for case,name,bad_hash in [('corrupt','safe.txt',True),('traversal','../escape.txt',False)]:
    base=Path(tempfile.mkdtemp(prefix=case+'-',dir=folder));stream=io.BytesIO()
    with ZipFile(stream,'w') as z:z.writestr(name,'test')
    payload=stream.getvalue();digest=bytes(32) if bad_hash else hashlib.sha256(payload).digest()
    exe=base/'test.exe';exe.write_bytes(stub+payload+b'PBSETUP1'+struct.pack('<q',len(payload))+digest)
    target=base/'extract';result=subprocess.run([str(exe),'--self-test',str(target)],timeout=45)
    assert result.returncode==1,(case,result.returncode)
    error=Path(str(target)+'.error.txt').read_text(encoding='utf-8-sig')
    assert ('校验失败' if bad_hash else '不安全路径') in error,error
    assert not (base/'escape.txt').exists()
    print(case,'guard passed')
