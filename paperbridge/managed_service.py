"""One authenticated, short-lived service owned by a Zotero translation task."""
import json
import os
import threading
import time
from pathlib import Path
from . import config
from .server import Bridge

def write_status(path, value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
    temporary.replace(path)

def serve_session(session_file,get_config=None,idle_timeout=90):
    session_file=Path(session_file).resolve();ready=session_file.with_suffix('.ready.json')
    stopped=threading.Event();bridge=None
    try:
        session=json.loads(session_file.read_text(encoding='utf-8'))
        token=session['token'];instance=session['instance_id']
        if not isinstance(token,str) or len(token)<32 or not isinstance(instance,str):raise ValueError('无效服务会话')
        from .zotero_config import ZoteroConfigStore
        store=ZoteroConfigStore(session.get('settings_file',config.DATA/'zotero/settings.json'))
        bridge=Bridge(get_config or store.load,port=0,token=token,instance_id=instance,stop_event=stopped,
                      settings_store=store)
        bridge.start()
        write_status(ready,{'status':'ready','port':bridge.http.server_port,'instance_id':instance,'pid':os.getpid()})
        while not stopped.wait(.25):
            # The plugin polls while translating. A crashed/closed Zotero must
            # not leave a Python interpreter and native PDF libraries resident.
            if time.monotonic()-bridge.last_activity>idle_timeout:stopped.set()
    except Exception as exc:
        write_status(ready,{'status':'error','message':str(exc)})
    finally:
        if bridge:
            bridge.close()
            # Give cancellation time to finish temporary output safely.
            if bridge.running_lock.acquire(timeout=8):bridge.running_lock.release()
            ready.unlink(missing_ok=True)
        session_file.unlink(missing_ok=True)

