"""Remove overwritten generic color operands without rewriting painted colors.

BabelDOC can replay an obsolete SCN after selecting a new color space, then
immediately set the actual color. Readers still diagnose the obsolete operand
count. Delete only such dead setters, before any paint or stack boundary.
"""

SETTERS={'SC':'stroke','SCN':'stroke','sc':'fill','scn':'fill'}
CHANNEL={**SETTERS,'G':'stroke','RG':'stroke','K':'stroke','CS':'stroke',
         'g':'fill','rg':'fill','k':'fill','cs':'fill'}
# These operations neither paint nor save/restore colors. All other operators
# are barriers, including unknown extensions and inline images.
NEUTRAL=set('cm w J j M d ri i gs m l c v y h re n W W* BT ET Tc Tw Tz TL Tf Tr Ts Td TD Tm T* MP DP BMC BDC EMC BX EX'.split())


def dead_color_setters(operators):
    pending={};removed=[]
    for index,op in enumerate(operators):
        if op in CHANNEL:
            channel=CHANNEL[op]
            if channel in pending:removed.append(pending.pop(channel))
            if op in SETTERS:pending[channel]=index
        elif op not in NEUTRAL:pending.clear()
    return sorted(removed)


def clean_stream(data):
    # A PDF tokenizer protects literal strings, comments, hex strings and inline
    # image bytes. Never search-and-replace operators in arbitrary stream data.
    from babeldoc.format.pdf.new_parser.tokenizer import ContentStreamTokenizer,TokenizerError
    parser=ContentStreamTokenizer(data);spans=[];operators=[];start=0
    try:
        for operation in parser.iter_operation_stream():
            spans.append((start,parser.pos));operators.append(operation.operator);start=parser.pos
    except (TokenizerError,ValueError,TypeError):
        return data,0
    deleted=dead_color_setters(operators)
    if not deleted:return data,0
    result=[];start=0
    for index in deleted:
        a,b=spans[index];result.append(data[start:a]);result.append(b' ');start=b
    result.append(data[start:])
    return b''.join(result),len(deleted)


def normalize_color_history(pdf):
    """Only content streams and Form XObjects; image/font bytes are untouched."""
    streams={xref for page in pdf for xref in page.get_contents()}
    for xref in range(1,pdf.xref_length()):
        if pdf.xref_get_key(xref,'Subtype')==('name','/Form') and pdf.xref_is_stream(xref):streams.add(xref)
    total=0
    for xref in sorted(streams):
        data=pdf.xref_stream(xref);cleaned,count=clean_stream(data)
        if count:pdf.update_stream(xref,cleaned);total+=count
    return total
