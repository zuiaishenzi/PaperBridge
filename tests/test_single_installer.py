import hashlib
import io
import json
import random
import struct
import unittest
import os
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import test_updates
from installer.updates import Github,component_plan,file_hash
from installer.single_installer import RangeReader


class Response(io.BytesIO):
    def __init__(self,data,status,headers):super().__init__(data);self.status=status;self.headers=headers


class SingleInstallerTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Win32 extended path regression')
    def test_incremental_update_handles_long_staging_paths(self):
        from installer.core import filesystem_path,verify_payload
        # Reproduce the update-work/attempt nesting plus the packaged Gradio path.
        destination=self.fixture.base/('update-work-'+'a'*32)/('attempt-'+'b'*16)/'payload'
        name='.runtime/pdf2zh/Lib/site-packages/gradio/templates/node/build/client/_app/immutable/chunks/flowGraphTransformCoordinatesSystemBlock.CLhjDoJ.js.br'
        # Exercise both reusing and downloading long paths, with real checksums.
        for base in (self.fixture.current,self.fixture.stage):
            path=filesystem_path(base/name);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'unchanged')
        hashes=json.loads((self.fixture.stage/'bundle-manifest.json').read_text())
        hashes[name]=hashlib.sha256(b'unchanged').hexdigest()
        (self.fixture.stage/'bundle-manifest.json').write_text(json.dumps(hashes))
        stream=io.BytesIO()
        with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
            for entry in (*hashes,'bundle-manifest.json'):
                archive.writestr(entry,filesystem_path(self.fixture.stage/entry).read_bytes())
        payload=stream.getvalue()
        self.data=b'MZ'+payload+b'PBSETUP1'+struct.pack('<q',len(payload))+hashlib.sha256(payload).digest()
        self.asset.update(size=len(self.data),digest='sha256:'+hashlib.sha256(self.data).hexdigest())
        manifest,_=self.client.manifest()
        result=self.client.prepare(manifest,self.fixture.current,destination,lambda _:None)
        self.assertGreater(len(str(destination/name)),260)
        self.assertEqual(filesystem_path(destination/name).read_bytes(),b'unchanged')
        self.assertEqual(verify_payload(destination),'1.0.28')
        filesystem_path(self.fixture.current/name).unlink()
        result=self.client.prepare(manifest,self.fixture.current,destination.parent/'downloaded',lambda _:None)
        self.assertEqual(filesystem_path(Path(result['payload'])/name).read_bytes(),b'unchanged')
        self.assertEqual(verify_payload(Path(result['payload'])),'1.0.28')

    def setUp(self):
        self.fixture=test_updates.UpdateTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        f=self.fixture;data=random.Random(42).randbytes(1024*1024)
        for base in (f.current,f.stage):(base/'.runtime/pdf2zh/library.bin').write_bytes(data)
        for base in (f.current,f.stage):
            hashes={p.relative_to(base).as_posix():file_hash(p) for p in base.rglob('*') if p.is_file() and p.name!='bundle-manifest.json' and p.name!='installed-by-paperbridge.json'}
            (base/'bundle-manifest.json').write_text(json.dumps(hashes))
        stream=io.BytesIO()
        with ZipFile(stream,'w',ZIP_DEFLATED) as z:
            for p in sorted(f.stage.rglob('*')):
                if p.is_file():z.write(p,p.relative_to(f.stage).as_posix())
        payload=stream.getvalue()
        self.data=b'MZ'+b'stub'*256+payload+b'PBSETUP1'+struct.pack('<q',len(payload))+hashlib.sha256(payload).digest()
        name='PaperBridge-Setup-1.0.28-Windows-x64.exe'
        self.asset={'name':name,'size':len(self.data),'digest':'sha256:'+hashlib.sha256(self.data).hexdigest(),
            'browser_download_url':'https://github.com/owner/repo/releases/download/v1.0.28/'+name}
        self.release={'tag_name':'v1.0.28','assets':[self.asset]};self.hits=[];self.full=False;self.bad_range=False
        self.client=Github('owner/repo',cache_dir=f.base)
        self.client.release=lambda tag=None:self.release
        self.client.request=self.request

    def request(self,url,headers=None):
        self.hits.append(headers)
        if self.full:return Response(self.data,200,{})
        span=headers['Range'].removeprefix('bytes=');start,end=map(int,span.split('-'))
        return Response(self.data[start:end+1],206,{'Content-Range':f'bytes {start}-{end}/{len(self.data)+(1 if self.bad_range else 0)}'})

    def test_single_exe_manifest_and_incremental_reuse(self):
        manifest,release=self.client.manifest();plan=component_plan(manifest,self.fixture.current)
        self.assertLess(plan['download_bytes'],len(self.data)+2*1024*1024)
        result=self.client.prepare(manifest,self.fixture.current,self.fixture.base/'delta/payload',lambda _:None)
        self.assertGreater(result['reused_files'],3)
        self.assertLess(result['downloaded_bytes'],len(self.data)//2)
        self.assertFalse(result['full_download_fallback'])
        self.assertEqual((Path(result['payload'])/'.runtime/pdf2zh/library.bin').read_bytes(),(self.fixture.stage/'.runtime/pdf2zh/library.bin').read_bytes())

    def test_range_unsupported_uses_verified_full_installer(self):
        self.full=True;manifest,_=self.client.manifest()
        result=self.client.prepare(manifest,self.fixture.current,self.fixture.base/'fallback/payload',lambda _:None)
        self.assertTrue(result['full_download_fallback']);self.assertEqual(result['downloaded_bytes'],0)
        self.assertEqual(len(list(self.fixture.base.glob('.paperbridge-installer-*.exe'))),1)
        self.assertFalse(list(self.fixture.base.glob('*.part')))

    def test_mismatched_content_range_is_rejected(self):
        self.bad_range=True
        with self.assertRaisesRegex(ValueError,'范围不匹配'):self.client.manifest()

    def test_small_read_uses_existing_warm_range_without_expanding_it(self):
        reader=RangeReader(self.request,self.asset,self.fixture.base)
        reader.prefetch(0,4000);hits=len(self.hits)
        reader.seek(100);self.assertEqual(reader.read(10),self.data[100:110])
        self.assertEqual(len(self.hits),hits)
        reader.close()

    def test_full_download_hash_failure_closes_temporary_file(self):
        self.full=True;self.asset['digest']='sha256:'+'0'*64
        reader=RangeReader(self.request,self.asset,self.fixture.base)
        with self.assertRaisesRegex(ValueError,'完整安装包校验失败'):reader.read(8)
        self.assertIsNone(reader.full);reader.close()

    def test_changed_published_installer_is_rejected(self):
        manifest,_=self.client.manifest();self.asset['digest']='sha256:'+'0'*64
        with self.assertRaisesRegex(ValueError,'发生变化'):
            self.client.prepare(manifest,self.fixture.current,self.fixture.base/'changed/payload',lambda _:None)

    def test_corrupt_file_with_valid_zip_crc_is_rejected_by_manifest_hash(self):
        source=io.BytesIO(self.data);target=io.BytesIO()
        with ZipFile(source) as original,ZipFile(target,'w',ZIP_DEFLATED) as forged:
            for entry in original.infolist():
                data=original.read(entry)
                forged.writestr(entry,b'x'*len(data) if entry.filename=='module.py' else data)
        payload=target.getvalue()
        self.data=b'MZ-stub'+payload+b'PBSETUP1'+struct.pack('<q',len(payload))+hashlib.sha256(payload).digest()
        self.asset.update(size=len(self.data),digest='sha256:'+hashlib.sha256(self.data).hexdigest())
        (self.fixture.current/'module.py').write_bytes(b'corrupt local file requiring replacement')
        manifest,_=self.client.manifest();before=(self.fixture.current/'module.py').read_bytes()
        with self.assertRaisesRegex(ValueError,'文件校验失败'):
            self.client.prepare(manifest,self.fixture.current,self.fixture.base/'corrupt/payload',lambda _:None)
        self.assertEqual((self.fixture.current/'module.py').read_bytes(),before)


if __name__=='__main__':unittest.main()
