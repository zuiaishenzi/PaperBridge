"""Lift covered CJK glyphs using their original PDF character codes and font."""
import re
import pymupdf as fitz


def cmap_codes(document,xref):
    kind,value=document.xref_get_key(xref,'ToUnicode')
    if kind!='xref':return {}
    text=document.xref_stream(int(value.split()[0])).decode('latin1');codes={}
    def add(source,target):
        try:
            unicode=bytes.fromhex(target).decode('utf-16-be')
            if len(unicode)==1:codes.setdefault(ord(unicode),source)
        except (ValueError,UnicodeError):pass
    for body in re.findall(r'beginbfchar(.*?)endbfchar',text,re.S):
        for source,target in re.findall(r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>',body):add(source,target)
    for body in re.findall(r'beginbfrange(.*?)endbfrange',text,re.S):
        for first,last,target in re.findall(r'<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*(<[^>]+>|\[[^\]]*\])',body):
            start,end=int(first,16),int(last,16)
            if end-start>65535:continue
            values=re.findall(r'<([0-9a-fA-F]+)>',target)
            if target.startswith('['):
                for index,value in enumerate(values[:end-start+1]):add(f'{start+index:0{len(first)}x}',value)
            elif values:
                base=int(values[0],16)
                for index in range(end-start+1):add(f'{start+index:0{len(first)}x}',f'{base+index:0{len(values[0])}x}')
    return codes


def font_alias(document,page,xref,name):
    kind,value=document.xref_get_key(page.xref,'Resources')
    if kind=='xref':owner=int(value.split()[0]);prefix=''
    elif kind=='dict':owner=page.xref;prefix='Resources/'
    else:return False
    kind,value=document.xref_get_key(owner,prefix+'Font')
    if kind=='xref':owner=int(value.split()[0]);prefix=''
    else:prefix+='Font/'
    document.xref_set_key(owner,prefix+name,f'{xref} 0 R')
    return True


def repair_white_masks(document,protected):
    repaired=0
    for index,page in enumerate(document):
        if page.rotation:continue
        zones=[fitz.Rect(b) for i,b in protected if i==index];clips={};masks=[]
        for drawing in page.get_drawings(extended=True):
            level=drawing.get('level',0);clips={k:v for k,v in clips.items() if k<=level}
            if drawing['type']=='clip':clips[level]=drawing['scissor'];continue
            items=drawing.get('items',[])
            if drawing.get('fill')!=(1.,1.,1.) or drawing.get('fill_opacity',1)<.99 or len(items)!=1 or items[0][0]!='re':continue
            box=fitz.Rect(drawing['rect'])
            for clip in clips.values():box &= clip
            if not box.is_empty:masks.append((drawing['seqno'],box))
        if not masks:continue
        fonts={}
        for font in page.get_fonts(full=True):
            xref,_,kind,base,_,encoding=font[:6]
            if not xref or kind!='Type0' or encoding!='Identity-H':continue
            codes=cmap_codes(document,xref)
            if not codes:continue
            for alias in (base,base.split('+',1)[-1]):
                fonts[alias]=(xref,codes)
                if alias.endswith(' Regular'):fonts[alias[:-8]]=(xref,codes)
        candidates=[];seen=set();aliases={};font_names={font[4] for font in page.get_fonts(full=True)}
        for span in page.get_texttrace():
            if span.get('dir')!=(1.,0.) or span.get('type',0)!=0 or span.get('opacity',1)<.99 or len(span.get('color',())) not in (1,3,4):continue
            font=fonts.get(span['font'])
            if not font:continue
            for char in span['chars']:
                if not 0x4e00<=char[0]<=0x9fff or char[0] not in font[1]:continue
                box=fitz.Rect(char[3]);center=(box.tl+box.br)/2
                if any(box.intersects(zone) for zone in zones):continue
                if not any(seq>span['seqno'] and center in mask for seq,mask in masks):continue
                key=(char[0],round(char[2][0],3),round(char[2][1],3))
                if key in seen:continue
                name=next((name for name,xref in aliases.items() if xref==font[0]),None)
                if name is None:
                    number=len(font_names);name='PBMaskLift'+str(number)
                    while name in font_names:number+=1;name='PBMaskLift'+str(number)
                    if not font_alias(document,page,font[0],name):continue
                    font_names.add(name);aliases[name]=font[0]
                seen.add(key);candidates.append((span,char,name,font[1][char[0]]))
        if not candidates:continue
        for span,char,name,code in candidates:
            box=fitz.Rect(char[3]);c=(box.tl+box.br)/2
            page.add_redact_annot(fitz.Rect(c.x-.01,c.y-.01,c.x+.01,c.y+.01),fill=False,cross_out=False)
        page.apply_redactions(images=0,graphics=0,text=0);page.wrap_contents()
        inverse=~page.transformation_matrix;commands=['q']
        for name,font in aliases.items():font_alias(document,page,font,name)
        for span,char,name,code in candidates:
            point=fitz.Point(char[2])*inverse;color=span.get('color',(0,0,0))
            operator={1:'g',3:'rg',4:'k'}.get(len(color))
            if not operator:continue
            commands.append(' '.join(f'{c:.6f}' for c in color)+' '+operator)
            commands.append(f'BT /{name} {span["size"]:.6f} Tf 1 0 0 1 {point.x:.6f} {point.y:.6f} Tm <{code}> Tj ET')
            repaired+=1
        commands.append('Q');xref=document.get_new_xref();document.update_object(xref,'<<>>');document.update_stream(xref,'\n'.join(commands).encode('ascii'))
        document.xref_set_key(page.xref,'Contents','['+' '.join(f'{x} 0 R' for x in page.get_contents()+[xref])+']')
    return repaired
