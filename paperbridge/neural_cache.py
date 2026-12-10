"""BabelDOC 0.6.2 layout-result cache, keyed by rendered page pixels.

This module is loaded only by the isolated professional worker.
"""
import hashlib
import json
import os
import threading
from pathlib import Path
import numpy as np
from babeldoc.docvision.doclayout import OnnxModel
from babeldoc.docvision.base_doclayout import YoloResult,YoloBox
from babeldoc.assets.assets import get_doclayout_onnx_model_path
from .config import ROOT

class CachedOnnxModel(OnnxModel):
    def __init__(self):
        self._stride=32
        self.lock=threading.RLock()
        self.loaded=False;self.hits=0;self.misses=0
        self.precomputed={};self.reused=0
        self.cache=ROOT/'.runtime/layout-cache-v062';self.cache.mkdir(parents=True,exist_ok=True)

    def predict(self,image,**kwargs):
        images=[image] if isinstance(image,np.ndarray) and len(image.shape)==3 else image
        results=[]
        for frame in images:
            key=hashlib.sha256(str(frame.shape).encode()+frame.tobytes()).hexdigest()
            path=self.cache/(key+'.json');result=None
            if path.exists():
                try:
                    data=json.loads(path.read_text(encoding='utf-8'))
                    result=YoloResult(names={int(k):v for k,v in data['names'].items()},
                        boxes=[YoloBox(xyxy=np.array(b['xyxy'],dtype=np.float32),conf=np.float32(b['conf']),cls=np.float32(b['cls'])) for b in data['boxes']])
                    self.hits+=1
                except (OSError,ValueError,KeyError,TypeError):result=None
            if result is None:
                if not self.loaded:
                    lock=self.lock;super().__init__(get_doclayout_onnx_model_path());self.lock=lock;self.loaded=True
                result=super().predict(frame,**kwargs)[0];self.misses+=1
                data={'names':result.names,'boxes':[{'xyxy':b.xyxy.tolist(),'conf':float(b.conf),'cls':int(b.cls)} for b in result.boxes]}
                temporary=path.with_suffix(f'.{os.getpid()}.tmp')
                temporary.write_text(json.dumps(data),encoding='utf-8');temporary.replace(path)
            results.append(result)
        return results

    def handle_document(self,pages,mupdf_doc,translate_config,save_debug_image):
        if not self.precomputed:
            yield from super().handle_document(pages,mupdf_doc,translate_config,save_debug_image)
            return
        for page in pages:
            translate_config.raise_if_cancelled()
            result=self.precomputed[page.page_number]
            if translate_config.debug:
                from babeldoc.format.pdf.document_il.utils.mupdf_helper import get_no_rotation_img
                pix=get_no_rotation_img(mupdf_doc[page.page_number])
                image=np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width,3)[:,:,::-1]
                save_debug_image(image,result,page.page_number+1)
            self.reused+=1
            yield page,result
