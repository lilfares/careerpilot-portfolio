"""Local, account-scoped CSV import and Sent recipient export. Never sends mail."""
import csv
import io
import re

from fastapi import HTTPException
import contacts
import gmail_hq as gmail
import research

MAX_ROWS=20000
MAX_CHARS=2000000
# Same strict mailbox syntax as the application review.
EMAIL=re.compile(r"[A-Za-z0-9_+%-]+(?:\.[A-Za-z0-9_+%-]+)*@(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}")
EXCLUDED_ROLE=re.compile(r'\b(?:help\s*desk|IT support|technical support|service desk)\b|الدعم الفني',re.I)
PERSONAL_DOMAINS={'gmail.com','googlemail.com','outlook.com','hotmail.com','live.com','yahoo.com','icloud.com','aol.com','proton.me','protonmail.com','mail.com'}

def _header(s):
    return re.sub(r'[\s_\-/]+','',s.strip().lstrip('\ufeff').casefold())

HEADERS={
    'email':('email','email address','to','address','recipient','recipient email','contact email','recruitment email','hr email','البريد الإلكتروني','البريد الالكتروني','ايميل','إيميل','الايميل','الإيميل'),
    'company':('company','company name','employer','organization','organisation','business','اسم الشركة','الشركة','جهة العمل'),
    'role':('role','job title','position','vacancy','job','المسمى الوظيفي','الوظيفة'),
    'evidence':('evidence','published evidence / limitations','description','tailoring focus','sector','industry','الدليل'),
    'source':('source','source url','website','url','المصدر','الرابط'),
    'location':('location','city','الموقع','المدينة'),
}
ALIASES={_header(name):key for key,names in HEADERS.items() for name in names}

def _clean(s,limit):
    # Remove controls/newlines (especially in names and titles), never evaluate cells.
    return re.sub(r'[\x00-\x1f\x7f]+',' ',str(s or '')).strip()[:limit]

def _address(s):
    s=_clean(s,260).casefold()
    if s.startswith("'") and s[1:2] in '=+-@':s=s[1:]
    if len(s)>254 or not EMAIL.fullmatch(s):return ''
    try:return gmail.address(s).casefold()
    except HTTPException:return ''

def _company(s):
    s=_clean(s,150)
    # Round-trip Excel-safe export without adding an apostrophe to employer names.
    if s.startswith("'") and s[1:2] in '=+-@':s=s[1:]
    return s

def company_label(address):
    domain=address.rsplit('@',1)[-1]
    return '' if domain in PERSONAL_DOMAINS else domain

def _rows(text):
    if len(text)>MAX_CHARS:raise HTTPException(413,'CSV must be smaller than 2 MB.')
    text=text.lstrip('\ufeff')
    if not text.strip():raise HTTPException(400,'The CSV is empty.')
    try:dialect=csv.Sniffer().sniff(text[:8192],delimiters=',;\t')
    except csv.Error:dialect=csv.excel
    try:
        reader=csv.reader(io.StringIO(text,newline=''),dialect,strict=True)
        first=next((row for row in reader if any(x.strip() for x in row)),None)
        if not first:raise HTTPException(400,'The CSV is empty.')
        columns={}
        for i,col in enumerate(first):
            label=ALIASES.get(_header(col))
            if label and label not in columns:columns[label]=i
        header='email' in columns
        if not header:
            # Accept a one-column list or either order of email/company without a header.
            matches=[i for i,v in enumerate(first) if _address(v)]
            if len(matches)!=1 or len(first)>2:
                raise HTTPException(400,'CSV needs an Email column. Company is optional.')
            columns={'email':matches[0]}
            if len(first)==2:columns['company']=1-matches[0]
        from itertools import chain
        for i,row in enumerate(reader if header else chain([first],reader),1):
            if i>MAX_ROWS:raise HTTPException(413,'CSV limit is 20,000 rows.')
            if not any(x.strip() for x in row):continue
            def at(key):
                j=columns.get(key)
                return row[j] if j is not None and j<len(row) else ''
            address=_address(at('email'))
            company=_company(at('company'))
            role=_clean(at('role'),190) or 'General inquiry'
            if not address or EXCLUDED_ROLE.search(role):
                yield None
                continue
            source=_clean(at('source'),2048)
            if source and not research.public_link(source):source=''
            yield (address,company,role,_clean(at('evidence'),1400),source,_clean(at('location'),150))
    except csv.Error:
        raise HTTPException(400,'Malformed CSV. Export as UTF-8 CSV and try again.')

def import_file(current,text):
    """Parse fully before committing so a malformed file never partially imports."""
    parsed=list(_rows(text))
    key=contacts.owner(current)
    counts={'added':0,'already_sent':0,'already_imported':0,'duplicates':0,'invalid':0,'total':len(parsed)}
    seen=set()
    with contacts.db() as c:
        # Reserve the write transaction before reading so concurrent import does not race.
        c.execute('BEGIN IMMEDIATE')
        sent={r[0] for r in c.execute('SELECT address FROM recipients WHERE account=?',(key,))}
        existing={r[0] for r in c.execute('SELECT address FROM csv_leads WHERE account=?',(key,))}
        for row in parsed:
            if row is None:counts['invalid']+=1;continue
            address,company,role,evidence,source,location=row
            if address==key:counts['invalid']+=1;continue
            if address in seen:counts['duplicates']+=1;continue
            seen.add(address)
            if address in sent:
                counts['already_sent']+=1
                if company:
                    c.execute('INSERT OR IGNORE INTO contact_companies VALUES(?,?,?)',(key,address,company))
                continue
            if company:
                c.execute('INSERT OR IGNORE INTO contact_companies VALUES(?,?,?)',(key,address,company))
            if address in existing:
                counts['already_imported']+=1
                if company:
                    c.execute("UPDATE csv_leads SET company=? WHERE account=? AND address=? AND company=''",(company,key,address))
                continue
            c.execute('INSERT INTO csv_leads(account,address,company,role,evidence,source,location) VALUES(?,?,?,?,?,?,?)',
                      (key,address,company,role,evidence,source,location))
            existing.add(address)
            counts['added']+=1
    return {**counts,**leads(current)}

def leads(current):
    with contacts.db() as c:
        rows=c.execute('''SELECT l.address,l.company,l.role,l.evidence,l.source,l.location
            FROM csv_leads l
            WHERE l.account=? AND NOT EXISTS (SELECT 1 FROM recipients r
                WHERE r.account=l.account AND r.address=l.address)
            ORDER BY l.rowid''',(contacts.owner(current),)).fetchall()
    return {'rows':[{'to':a,'company':company or company_label(a) or 'Unknown company','role':role,
                     'evidence':evidence,'source':source,'location':location,
                     'context':'Imported CSV contact. Verify the employer and recruitment channel before sending.',
                     'manual':True,'key':a} for a,company,role,evidence,source,location in rows],
            'remaining':len(rows)}

def _spreadsheet_safe(s):
    # Prevent Excel/Sheets from treating user-supplied cells as formulas.
    return "'"+s if s and s[0] in '=+-@\t\r' else s

def export_sent(current):
    """Unique actual Sent recipients only, including Gmail sends outside CareerPilot."""
    with contacts.db() as c:
        rows=c.execute('''SELECT r.address,COALESCE(n.company,'')
            FROM recipients r LEFT JOIN contact_companies n
              ON n.account=r.account AND n.address=r.address
            WHERE r.account=? AND r.origin IN ('gmail-sent','hq-send','sent-check')
            ORDER BY r.address''',(contacts.owner(current),)).fetchall()
    buf=io.StringIO(newline='')
    writer=csv.writer(buf)
    writer.writerow(['email','company'])
    for address,company in rows:
        # A domain is a transparent fallback, not a verified employer name.
        writer.writerow([_spreadsheet_safe(address),_spreadsheet_safe(company or company_label(address))])
    return buf.getvalue().encode('utf-8-sig')
