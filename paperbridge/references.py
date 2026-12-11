"""Recognize references continuing at the top of the next PDF column."""
import re

def bibliographic(text):
    names=re.findall(r'\b[A-Z][\w’\-]+,\s*(?:[A-Z]\.?[-.]?){1,4}|\b[A-Z][\w’\-]+\s+(?:[A-Z]\.?[-.]?){1,4}(?=[,;\s(]|$)',text)
    return len(names)>=2 and bool(re.search(r'\b(?:19|20)\d{2}[a-z]?\b',text))

def protect_columns(rows,width,heading,biography):
    headings=[r for r in rows if heading.fullmatch(r.text)]
    for column in (0,1):
        text=[r for r in rows if r.kind=='text' and int((r.bbox[0]+r.bbox[2])/2>=width/2)==column]
        seeds=[r for r in text if bibliographic(r.text)]
        follows_left_heading=column==1 and any(r.bbox[0]<width/2 for r in headings)
        # A dense author/year column can be identified even when the header
        # was merged into a block or omitted on a continuation page.
        dense=len(seeds)>=3 and len(seeds)/max(len(text),1)>=.6
        # Some MuPDF versions extract a complete IEEE bibliography column as
        # one block, rather than separate entries. Count its explicit bylines.
        merged_entries=max((len(re.findall(r'\[\s*[0-9lIoO](?:\s*[0-9lIoO]){0,3}\s*\]\s*[A-Z]|(?:^|\s)\d{1,3}[.)]\s+[A-Z][\w’\-]+',r.text)) for r in seeds),default=0)
        merged_column=len(text)==1 and merged_entries>=2
        joined=' '.join(r.text for r in sorted(text,key=lambda r:r.bbox[1]))
        numbered=len(re.findall(r'\[\s*[0-9lIoO](?:\s*[0-9lIoO]){0,3}\s*\]\s*[A-Z]',joined))
        continued=follows_left_heading and numbered>=2 and bibliographic(joined)
        if continued or (follows_left_heading and (len(seeds)>=2 or merged_column)) or dense or (merged_column and merged_entries>=3):
            for region in text:
                if not biography.match(region.text):region.kind='reference'
