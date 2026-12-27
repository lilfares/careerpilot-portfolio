import base64,re
from fastapi import HTTPException
from pydantic import BaseModel,Field
MIME={'pdf':'application/pdf','docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      'xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','txt':'text/plain','md':'text/markdown',
      'csv':'text/csv','png':'image/png','jpg':'image/jpeg','jpeg':'image/jpeg','webp':'image/webp'}
class Upload(BaseModel):
    name:str=Field(max_length=150)
    data:str=Field(max_length=7000000)
def unpack(item):
    name=item.name
    ext=name.rsplit('.',1)[-1].lower()
    if not re.fullmatch(r'(?![. ])[^\\/:*?"<>|\x00-\x1f\u202a-\u202e\u2066-\u2069]{1,140}\.[a-zA-Z0-9]+',name) or ext not in MIME:
        raise HTTPException(400,'Choose a PDF, DOCX, CSV, XLSX, TXT, MD, PNG, JPG or WEBP file.')
    try: raw=base64.b64decode(item.data,validate=True)
    except ValueError: raise HTTPException(400,'Unable to read the attachment.')
    if not 0<len(raw)<=5000000:raise HTTPException(400,'File must be between 1 byte and 5 MB.')
    return name,raw,MIME[ext]
