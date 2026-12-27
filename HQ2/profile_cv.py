"""Local CV extraction, no PDF uploads to external services or automatic changes."""
import io, json, os, re, subprocess, sys, zipfile
from pathlib import Path
from xml.etree import ElementTree
from fastapi import HTTPException
import writing
from upload_data import Upload,unpack

def pdf(raw):
    programs=[Path(sys.executable),Path.home()/'LocalAI/.venv/Scripts/python.exe']
    for exe in programs:
        if not exe.is_file():continue
        try:
            proc=subprocess.run([str(exe),'-I','-B',str(Path(__file__).resolve())],input=raw,capture_output=True,
                    timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if proc.returncode==0:return proc.stdout.decode('utf-8')
        except (OSError,subprocess.SubprocessError,UnicodeError):continue
    raise HTTPException(400,'PDF extraction unavailable. Use a text-based PDF, DOCX or TXT, or enter your profile manually.')

def docx(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info=z.getinfo('word/document.xml')
        if info.file_size>4000000:raise ValueError()
        xml=z.read(info)
        if b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():raise ValueError()
        root=ElementTree.fromstring(xml)
        ns='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        return '\n'.join(''.join(t.text or '' for t in p.iter(ns+'t')) for p in root.iter(ns+'p'))

def analyze(cv:Upload):
    name,raw,mime=unpack(cv)
    ext=name.rsplit('.',1)[-1].lower()
    try:
        if ext=='txt':content=raw.decode('utf-8-sig')
        elif ext=='docx':content=docx(raw)
        elif ext=='pdf':content=pdf(raw)
        else:raise ValueError()
    except (ValueError,KeyError,RuntimeError,zipfile.BadZipFile,ElementTree.ParseError,EOFError):
        raise HTTPException(400,'Could not read this CV. Choose a text-based PDF, DOCX or UTF-8 TXT.')
    text=' '.join(content.split())[:40000]
    if len(text)<60:raise HTTPException(400,'Too little readable text. Use a text-based CV or type your profile.')
    skills=writing.skills(text)
    checks=[]
    for pattern,label in [(r'education|university|bachelor|الجامعة|بكالوريوس','Education'),(r'\b(?:experience|internship|training|trainee|intern)\b|خبرة|تدريب','Experience or training'),(r'projects?|built|developed|مشروع','Project evidence'),(r'@[\w.-]+\.[a-z]{2,}','Email contact')]:
        if not re.search(pattern,text,re.I):checks.append(label)
    if not skills:checks.append('Technical keywords')
    facts=[]
    for line in content.splitlines():
        line=' '.join(line.split())
        if not 25<=len(line)<=280 or re.search(r'@|https?://|\d[\d ()+-]{7,}\d',line):continue
        if re.search(r'(?i)\b(?:training|internship|built|designed|developed|project|SQL|Oracle|SAUDIA|Information Systems)\b|تدريب|مشروع',line):
            facts.append(line)
    return dict(skills=skills,checks=checks,facts=list(dict.fromkeys(facts))[:5])

if __name__=='__main__':
    from pypdf import PdfReader
    doc=PdfReader(io.BytesIO(sys.stdin.buffer.read()),strict=False)
    if doc.is_encrypted or len(doc.pages)>15:raise ValueError()
    sys.stdout.buffer.write('\n'.join((p.extract_text() or '')[:12000] for p in doc.pages).encode('utf8'))
