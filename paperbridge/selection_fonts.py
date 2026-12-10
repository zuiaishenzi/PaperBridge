"""Use embedded CJK typographic metrics for reader selection geometry."""
import re
import struct


def typographic_font(data):
    """Patch only SFNT line metrics and checksums; glyph tables stay intact."""
    if data[:4] not in (b'\0\1\0\0',b'true'):return None
    count=struct.unpack_from('>H',data,4)[0]
    tables={}
    for index in range(count):
        record=12+index*16
        tag,_,offset,length=struct.unpack_from('>4sIII',data,record)
        tables[tag]=(record,offset,length)
    if not all(tag in tables for tag in (b'head',b'hhea',b'OS/2')):return None
    _,head,_=tables[b'head'];record,hhea,length=tables[b'hhea'];_,os2,os2length=tables[b'OS/2']
    if os2length<72:return None
    em=struct.unpack_from('>H',data,head+18)[0]
    current=struct.unpack_from('>h',data,hhea+4)[0]
    ascent,descent=struct.unpack_from('>hh',data,os2+68)
    if current<=em or not (0<ascent<=em and -em*.5<=descent<=0):return None
    patched=bytearray(data);struct.pack_into('>hh',patched,hhea+4,ascent,descent)
    def checksum(value):
        value=bytes(value)+b'\0'*((-len(value))%4)
        return sum(struct.unpack('>'+str(len(value)//4)+'I',value))&0xffffffff
    struct.pack_into('>I',patched,record+4,checksum(patched[hhea:hhea+length]))
    struct.pack_into('>I',patched,head+8,0)
    struct.pack_into('>I',patched,head+8,(0xb1b0afba-checksum(patched))&0xffffffff)
    return bytes(patched),ascent*1000/em,descent*1000/em


def normalize_cjk_font_metrics(document):
    changed=0;seen=set()
    for page in document:
        for xref,_,_,name,*_ in page.get_fonts(full=True):
            if xref in seen or 'SourceHan' not in name.replace(' ',''):continue
            seen.add(xref)
            descendants=document.xref_get_key(xref,'DescendantFonts')[1]
            child=re.search(r'(\d+)\s+0\s+R',descendants)
            if not child:continue
            descriptor=document.xref_get_key(int(child[1]),'FontDescriptor')[1]
            match=re.fullmatch(r'(\d+)\s+0\s+R',descriptor)
            if not match:continue
            fd=int(match[1]);file_ref=document.xref_get_key(fd,'FontFile2')[1]
            match=re.fullmatch(r'(\d+)\s+0\s+R',file_ref)
            if not match:continue
            program=int(match[1])
            # Zotero clamps hhea ascent > 1 em to .75 em, although these
            # fonts provide suitable CJK typographic metrics in OS/2.
            result=typographic_font(document.xref_stream(program))
            if result is None:continue
            data,ascent,descent=result
            document.update_stream(program,data)
            document.xref_set_key(fd,'Ascent',str(ascent))
            document.xref_set_key(fd,'Descent',str(descent))
            changed+=1
    return changed
