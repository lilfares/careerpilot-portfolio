"""CSV and batch workflow regressions. Fake accounts only; no external mail."""
import base64
import csv
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'HQ2'))
from fastapi import HTTPException
from fastapi.testclient import TestClient
import contacts, csv_contacts, gmail_hq, pilot, server

class CSVTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.local=patch.object(gmail_hq,'LOCAL',Path(self.temp.name)/'gmail.dpapi')
        self.local.start()
        self.addCleanup(self.local.stop)
        self.user={'email':'candidate@example.com','access':'fake','session_id':'test-session','expiry':time.time()+500}
        self.other={'email':'different@example.com'}
        self.client=TestClient(server.app,base_url='http://127.0.0.1:8765')
        self.headers={'X-HQ':'1','Origin':'http://127.0.0.1:8765'}

    def test_import_1000_contacts_and_dedup(self):
        previous='jobs@old.example'
        contacts.record(self.user,[previous],'gmail-sent')
        text='\ufeffCompany,Email,Location,Published evidence / limitations,Source URL\n'
        text+='Old Company,Jobs@Old.Example,Riyadh,Old,https://old.example/\n'
        text+='Repeat,jobs@new1.example,Riyadh,Duplicate,\n'
        text+='Invalid,not-an-email,Riyadh,Invalid,\n'
        text+=''.join(f'Company {n},JOBS@new{n}.example,Riyadh,ERP and SQL,https://new{n}.example/careers\n' for n in range(1,1001))
        out=csv_contacts.import_file(self.user,text)
        self.assertEqual(out['added'],1000)
        self.assertEqual(out['already_sent'],1)
        self.assertEqual(out['duplicates'],1)
        self.assertEqual(out['invalid'],1)
        self.assertEqual(out['remaining'],1000)
        self.assertEqual(out['rows'][20]['location'],'Riyadh')
        self.assertFalse(contacts.has(self.user,'jobs@new2.example'))
        self.assertEqual(csv_contacts.leads(self.other)['remaining'],0)
        self.assertEqual(csv_contacts.import_file(self.user,text)['added'],0)
        self.assertEqual(csv_contacts.import_file(self.user,text)['already_imported'],1000)
        contacts.accepted(self.user,'jobs@new2.example',{'id':'sent2'},'Company 2')
        self.assertEqual(csv_contacts.leads(self.user)['remaining'],999)
        self.assertEqual(contacts.status(self.user)['count'],2)

    def test_export_names_csv_safe_and_not_unsent(self):
        contacts.record(self.user,['jobs@old.example','one@gmail.com'],'gmail-sent')
        contacts.accepted(self.user,'jobs@known.example',{'id':'1'},'Saudi, Systems')
        contacts.accepted(self.user,'jobs@formula.example',{'id':'2'},'=HYPERLINK("https://example.com")')
        csv_contacts.import_file(self.user,'Company,Email\nشركة تجريبية,jobs@new.example\nActual Old,jobs@old.example')
        rows=dict((x['email'],x['company']) for x in csv.DictReader(io.StringIO(csv_contacts.export_sent(self.user).decode('utf-8-sig'))))
        self.assertEqual(rows['jobs@known.example'],'Saudi, Systems')
        self.assertTrue(rows['jobs@formula.example'].startswith("'="))
        self.assertEqual(rows['jobs@old.example'],'Actual Old')
        self.assertEqual(rows['one@gmail.com'],'')
        self.assertNotIn('jobs@new.example',rows)
        contacts.record(self.user,['jobs@new.example'],'gmail-sent')
        actual=dict((x['email'],x['company']) for x in csv.DictReader(io.StringIO(csv_contacts.export_sent(self.user).decode('utf-8-sig'))))
        self.assertEqual(actual['jobs@new.example'],'شركة تجريبية')

    def test_arabic_headers_semi_headerless_and_excluded(self):
        out=csv_contacts.import_file(self.user,'اسم الشركة;البريد الإلكتروني;المسمى الوظيفي\nشركة ألف;hr@alfa.example;Systems analyst\nشركة باء;hr@beta.example;IT Support\n')
        self.assertEqual(out['added'],1)
        self.assertEqual(out['invalid'],1)
        self.assertEqual(out['rows'][0]['company'],'شركة ألف')
        out=csv_contacts.import_file(self.user,'hr@gamma.example\nhr@delta.example\n')
        self.assertEqual(out['added'],2)
        self.assertEqual(out['rows'][-1]['role'],'General inquiry')

    def test_malformed_is_atomic(self):
        with self.assertRaises(HTTPException):
            csv_contacts.import_file(self.user,'Email,Company\njobs@good.example,Good\njobs@bad.example,"unterminated')
        self.assertEqual(csv_contacts.leads(self.user)['remaining'],0)

    def test_scan_saves_organization_labels_and_counts_addresses(self):
        responses=[{'messages':[{'id':'msg1'},{'id':'msg2'}]},
                   {'payload':{'headers':[{'name':'To','value':'Example Systems <jobs@example.org>, Alice <alice@gmail.com>'}]}},
                   {'payload':{'headers':[{'name':'Cc','value':'Example Systems <jobs@example.org>'}]}}]
        # Gmail metadata is requested only (no message bodies).
        def fake_call(access,path,**kwargs):
            if path=='messages':return responses[0]
            self.assertEqual(kwargs['params']['format'],'metadata')
            return responses[1] if path.endswith('msg1') else responses[2]
        with patch.object(gmail_hq,'call',side_effect=fake_call):
            result=contacts.scan_page(self.user,True)
        self.assertEqual(result['added'],2)
        self.assertTrue(result['done'])
        rows=dict((x['email'],x['company']) for x in csv.DictReader(io.StringIO(csv_contacts.export_sent(self.user).decode('utf-8-sig'))))
        self.assertEqual(rows['jobs@example.org'],'Example Systems')
        self.assertEqual(rows['alice@gmail.com'],'')

    def test_api_guard_export_and_import(self):
        account={'account':'test-session'}
        text='Email,Company\nhiring@example.org,Example Org\n'
        with patch.object(gmail_hq,'account',return_value=self.user):
            # Middleware enforces same-origin request and session route.
            self.assertEqual(self.client.post('/api/pilot/csv/import',json={**account,'text':text}).status_code,403)
            result=self.client.post('/api/pilot/csv/import',json={**account,'text':text},headers=self.headers)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()['added'],1)
            self.assertEqual(self.client.post('/api/pilot/csv/export',json=account,headers=self.headers).status_code,409)
            with contacts.db() as c:
                c.execute('INSERT INTO imports VALUES(?,?,?,?)',(contacts.owner(self.user),'',3,1))
            contacts.accepted(self.user,'hiring@example.org',{'id':'msg'},'Example Org')
            r=self.client.post('/api/pilot/csv/export',json=account,headers=self.headers)
            self.assertEqual(r.status_code,200)
            self.assertIn('attachment;',r.headers['content-disposition'])
            self.assertIn('hiring@example.org,Example Org',r.content.decode('utf-8-sig'))
            self.assertEqual(self.client.post('/api/pilot/csv/leads',json=account,headers=self.headers).json()['remaining'],0)

    def test_approved_send_persists_company_and_excludes_imported(self):
        csv_contacts.import_file(self.user,'Email,Company\njobs@company.example,Example Company\n')
        with contacts.db() as c:
            c.execute('INSERT INTO imports VALUES(?,?,?,?)',(contacts.owner(self.user),'',3,1))
        draft=pilot.Draft(company='Example Company',role='General inquiry',to='jobs@company.example',subject='Career opportunities',body='Hello, attached is my CV.')
        req=pilot.Review(account='test-session',drafts=[draft],files=[{'name':'CV.txt','data':base64.b64encode(b'example CV').decode()}])
        with patch.object(gmail_hq,'session',self.user),patch.object(gmail_hq,'requests',{}),patch.object(gmail_hq,'call',side_effect=[{'resultSizeEstimate':0},{'resultSizeEstimate':0},{'id':'fake-send','threadId':'fake-thread'}]) as call:
            review=pilot.preview(req)
            self.assertEqual(call.call_count,1)
            self.assertEqual(csv_contacts.leads(self.user)['remaining'],1)
            self.assertFalse(contacts.has(self.user,draft.to))
            result=pilot.send(pilot.Approval(account='test-session',ticket=review['ticket']))
            self.assertEqual(result['count'],1)
            self.assertEqual(csv_contacts.leads(self.user)['remaining'],0)
            self.assertIn('Example Company',csv_contacts.export_sent(self.user).decode('utf-8-sig'))

if __name__=='__main__':unittest.main()
