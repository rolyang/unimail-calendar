"""Synthetic messages that exercise the campus calendar policy offline."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import closing
from email.message import EmailMessage
from email import policy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"UniMail/app"))
import analysis
from analysis import analyze, result, classify_api, strip_secrets, ServiceError
from mailparse import read_mail, BERLIN, parse_mime, files, attachment_data
from storage import Store
from sync import fetch_new

ACCOUNT="student@example.invalid"
NOW="2026-10-01T10:00"
def message(number,subject,body,ics="",ref="",attachment=False):
    m=EmailMessage()
    m["Subject"]=subject
    m["Date"]="Wed, 30 Sep 2026 10:00:00 +0200"
    m["From"]="Department <office@example.invalid>"
    m["To"]=ACCOUNT
    m["Message-ID"]="<sample-"+str(number)+"@example.invalid>"
    if ref:
        m["In-Reply-To"]="<sample-"+str(ref)+"@example.invalid>"
    m.set_content(body)
    if ics:
        m.add_attachment(ics.encode(),maintype="text",subtype="calendar",filename="invite.ics")
    if attachment:
        m.add_attachment(b"offline attachment",maintype="application",subtype="pdf",filename="Flyer.pdf")
    return m.as_bytes(policy=policy.SMTP)

def invite(start="20261207T140000",end="20261207T143000",seq=0,method="REQUEST",uid="meeting-A",title="Rücksprache FA",zone="Europe/Berlin",extra=""):
    return "\r\n".join(["BEGIN:VCALENDAR","VERSION:2.0","METHOD:"+method,"BEGIN:VEVENT","UID:"+uid,
            "SEQUENCE:"+str(seq),"DTSTAMP:20261001T100000Z","ORGANIZER:mailto:tutor@example.invalid",
            "SUMMARY:"+title,"DTSTART;TZID="+zone+":"+start,"DTEND;TZID="+zone+":"+end,
            "ATTENDEE;ROLE=REQ-PARTICIPANT:mailto:"+ACCOUNT,extra,"END:VEVENT","END:VCALENDAR"])

SAMPLES=[
 ("Willkommen bei der Demo-Mailingliste","Ihr Passwort für die Liste. Es lautet:\n\nFIXTURE-ONLY",None),
 ("Certificate Request Processed","Your certificate has been issued successfully.\n- Valid until: 2027-12-01 13:00:00+01:00",None),
 ("Rücksprache FA","",None),
 ("Project review","Could we meet on November 24 at 14:00?",result("proposal",options=["2026-11-24T14:00"],quote="Could we meet")),
 ("Exam inspection","Drop in on October 20 between 13:30 and 14:00 in Room A.",result("optional",options=["2026-10-20T13:30"],end="2026-10-20T14:00",location="Room A")),
 ("[Demo] FA-Vortrag","Datum: Donnerstag 07.01.2027\nUhrzeit: 13:15 Uhr\nOrt: Raum A",None),
 ("Winter gathering","Join us on December 10 at 17:30. Please register by November 23.",result("optional",options=["2026-12-10T17:30"],deadline="2026-11-23")),
 ("Public webinar","The demo starts December 2 at 16:00.",result("optional",options=["2026-12-02T16:00"],location="Online")),
 ("Vortrag Forschungsarbeit","Datum: Montag, 09.11.2026\nUhrzeit: 13:15 Uhr\nOrt: Raum B",None)]
def fake_provider(facts,calls):
    def service(mail,key,context):
        def open_response(req,timeout):
            body=json.loads(req.data)
            calls.append(body)
            assert body["store"] is False
            assert body["text"]["format"]["strict"] is True
            return io.BytesIO(json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(facts)}]}]}).encode())
        return classify_api(mail,"offline-fixture",context,open_response)
    return service

class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"live"/"calendar.sqlite")
    def tearDown(self):
        self.temp.cleanup()
    def apply(self,n,subject,ics,ref=""):
        raw=message(n,subject,"",ics,ref)
        mid=self.store.ingest(raw,ACCOUNT)
        facts,info=analyze(read_mail(raw),"")
        self.store.apply(mid,facts,info,when=NOW)
        return mid
    def test_nine_classifications(self):
        states=[];calls=[]
        for i,(sub,body,api_facts) in enumerate(SAMPLES,1):
            ics=invite() if i==3 else invite("20261109T131500","20261109T134500",uid="defense",title=sub) if i==9 else ""
            raw=message(i,sub,body,ics,attachment=(i in (7,8)))
            mid=self.store.ingest(raw,ACCOUNT)
            f,info=analyze(read_mail(raw),"fixture",service=fake_provider(api_facts,calls))
            self.store.apply(mid,f,info,when=NOW)
            states.append(self.store.original(mid)["state"])
        self.assertEqual(states,["notice","notice","calendar","pending","notice","calendar","notice","notice","calendar"])
        self.assertEqual(len(calls),4)
        self.assertEqual(len(self.store.snapshot()["events"]),3)
        self.assertEqual(json.loads(self.store.original(7)["facts"])["deadline"],"2026-11-23")
        self.assertEqual(json.loads(self.store.original(2)["facts"])["expiry"],"2027-12-01T13:00")
        self.assertEqual(self.store.original(8)["attached"],1)
        self.assertEqual(json.loads(self.store.original(6)["facts"])["end"],"")
    def test_ics_move_duplicate_and_cancel(self):
        a=self.apply(3,"Rücksprache FA",invite())
        self.apply(3,"Rücksprache FA",invite())
        b=self.apply(12,"Rücksprache FA",invite("20261208T143000","20261208T150000",1))
        self.apply(13,"Rücksprache FA",invite())
        snap=self.store.snapshot()
        self.assertEqual(len(snap["events"]),1)
        self.assertEqual(len(snap["history"]),1)
        self.assertEqual(snap["history"][0]["replacement"],"2026-12-08T14:30")
        self.assertEqual(self.store.original(a)["event_id"],self.store.original(b)["event_id"])
        self.apply(14,"Rücksprache FA",invite(seq=2,method="CANCEL"))
        self.assertFalse(self.store.snapshot()["events"])
        self.assertEqual(len(self.store.snapshot()["history"]),2)
    def test_proposed_move_waits_for_selection(self):
        a=self.apply(3,"Rücksprache FA",invite())
        raw=message(4,"RE: Rücksprache FA","Could we move our meeting?",ref=3)
        b=self.store.ingest(raw,ACCOUNT)
        f=result("proposal",options=["2026-12-08T14:00","2026-12-09T15:00"],old_start="2026-12-07T14:00",quote="Could we move our meeting?")
        self.store.apply(b,f,when=NOW)
        self.assertEqual(self.store.snapshot()["events"][0]["start"],"2026-12-07T14:00")
        self.store.decide(b,"add",f["options"][1])
        self.store.decide(b,"add",f["options"][1])
        self.assertEqual(len(self.store.snapshot()["history"]),1)
        self.assertEqual(len(self.store.snapshot()["events"]),1)
        self.assertEqual(self.store.original(a)["event_id"],self.store.original(b)["event_id"])
    def test_manual_changes_survive_reanalysis(self):
        a=self.apply(3,"Rücksprache FA",invite())
        e=self.store.snapshot()["events"][0]
        self.store.edit(e|{"title":"My original title","start":"2026-12-07T15:00","end":""})
        self.apply(3,"Rücksprache FA",invite())
        self.assertEqual(self.store.snapshot()["events"][0]["start"],"2026-12-07T15:00")
        self.store.delete_event(e["id"])
        self.apply(13,"Rücksprache FA",invite(seq=1))
        self.assertFalse(self.store.snapshot()["events"])
    def test_optional_invitation_is_not_auto_added(self):
        a=self.apply(7,"Weihnachtsfeier",invite(title="Weihnachtsfeier"))
        self.assertFalse(self.store.snapshot()["events"])
        self.store.decide(a,"add","2026-12-07T14:00")
        self.assertEqual(len(self.store.snapshot()["events"]),1)
    def test_optional_dismiss_and_past(self):
        m=self.store.ingest(message(1,"Termin?","Tomorrow?"),ACCOUNT)
        self.store.apply(m,result("proposal",options=["2025-01-01T10:00"]),when=NOW)
        self.assertEqual(self.store.original(m)["state"],"notice")
        self.store.apply(m,result("proposal",options=["2028-01-01T10:00"]),when=NOW)
        self.store.decide(m,"dismiss")
        self.store.apply(m,result("confirmed",options=["2028-01-01T10:00"]),when=NOW)
        self.assertFalse(self.store.snapshot()["events"])
    def test_backup_restore_and_bad_backup(self):
        raw=message(1,"Optional","Text ä 中文",attachment=True)
        mid=self.store.ingest(raw,ACCOUNT)
        self.store.settings({"language":"de","uid_last":"7"})
        eid=self.store.edit({"title":"Manual","start":"2026-12-01","end":""})
        copy=Store(Path(self.temp.name)/"new"/"calendar.sqlite")
        copy.restore(self.store.backup())
        self.assertEqual(copy.original(mid)["raw"],raw)
        self.assertEqual(copy.snapshot()["events"][0]["id"],eid)
        self.assertEqual(copy.prefs(),self.store.prefs())
        with self.assertRaises(ValueError):copy.restore(b"not-a-backup")
        self.assertEqual(copy.original(mid)["raw"],raw)
    def test_utc_dst_and_windows_timezone(self):
        raw=message(1,"Rücksprache FA","",invite(start="20260707T120000Z",end="20260707T123000Z"))
        self.assertEqual(read_mail(raw)["calendar"][0]["start"],"2026-07-07T14:00")
        raw=message(2,"Rücksprache FA","",invite(zone="W. Europe Standard Time"))
        self.assertEqual(read_mail(raw)["calendar"][0]["start"],"2026-12-07T14:00")
    def test_attachments_html_and_privacy(self):
        m=EmailMessage();m["Subject"]="Original";m.set_content("plain text")
        m.add_alternative('<p>Link <a href="https://example.invalid">page</a></p><img src="https://example.invalid/tracker"><script>hidden</script>',subtype="html")
        m.add_attachment(b"\x00ABC",maintype="application",subtype="pdf",filename="original.pdf")
        raw=m.as_bytes();parsed=read_mail(raw)
        self.assertEqual(parsed["body"].strip(),"plain text")
        self.assertNotIn("tracker",parsed["html"]);self.assertNotIn("hidden",parsed["html"])
        self.assertEqual(attachment_data(files(parse_mime(raw))[0]),b"\x00ABC")
        self.assertNotIn("FIXTURE-ONLY",strip_secrets(SAMPLES[0][1]))
    def test_recurring_unknown_zone_require_review(self):
        for c in (invite(extra="RRULE:FREQ=WEEKLY"),invite(zone="Nonexistent/TZ")):
            f,info=analyze(read_mail(message(1,"Rücksprache FA","",c)),"")
            self.assertEqual(info,"review_calendar");self.assertFalse(f["options"])
    def test_readonly_imap_resume(self):
        calls=[]
        class Inbox:
            def __init__(self,*args,**kwargs):pass
            def login(self,username,password):calls.append(("login",username))
            def select(self,name,readonly):calls.append(("select",readonly));return "OK",[]
            def response(self,name):return name,[b"15" if name=="UIDVALIDITY" else b"3"]
            def logout(self):pass
            def uid(self,op,*args):
                calls.append((op,*args))
                if op=="search":return "OK",[b"1 2"]
                if args[-1]=="(UID FLAGS)":return "OK",[b"1 (UID 1 FLAGS ())",b"2 (UID 2 FLAGS (\\Seen))"]
                return "OK",[(b"metadata",message(args[0],"Hello "+args[0],"Body"))]
        for _ in range(2):fetch_new(self.store,ACCOUNT,"dummy",30,lambda *a:None,Inbox)
        self.assertIn(("login","student"),calls);self.assertIn(("select",True),calls)
        self.assertEqual([x[-1] for x in calls if x[0]=="fetch"],["(BODY.PEEK[])"]*2+["(UID FLAGS)"]*2)
        self.assertEqual(self.store.prefs()["uid_last"],"2")
    def test_api_unavailable_original_still_available(self):
        raw=message(1,"Question","Can we meet?")
        mid=self.store.ingest(raw)
        with self.assertRaisesRegex(ServiceError,"needs_key"):analyze(read_mail(raw),"")
        self.store.failed(mid,"needs_key")
        self.assertEqual(self.store.original(mid)["raw"],raw)
        self.assertEqual(self.store.queue(True),[mid])

    def test_confirmed_reply_clears_the_earlier_proposal(self):
        first=self.store.ingest(message(1,"Termin?","Friday at 2?"),ACCOUNT)
        when="2027-01-08T14:00"
        self.store.apply(first,result("proposal",options=[when]),when=NOW)
        reply=self.store.ingest(message(2,"RE: Termin?","See you then.",ref=1),ACCOUNT)
        self.store.apply(reply,result("confirmed",options=[when]),when=NOW)
        self.assertEqual(len(self.store.snapshot()["events"]),1)
        self.assertEqual(self.store.original(first)["state"],"calendar")
        self.assertEqual(self.store.original(first)["event_id"],self.store.original(reply)["event_id"])

    def test_forwarded_attachment_does_not_create_an_appointment(self):
        forwarded=parse_mime(message(1,"Rücksprache FA","",invite()))
        note=EmailMessage()
        note["Subject"]="Example invitation format"
        note.set_content("For reference.")
        note.add_attachment(forwarded,filename="Example.eml")
        parsed=read_mail(note.as_bytes())
        self.assertEqual(parsed["calendar"],[])
        self.assertTrue(any(f["name"]=="Example.eml" for f in parsed["attachments"]))

    def test_api_input_excludes_passwords_and_attachments(self):
        m=read_mail(message(1,"Test","Your password is PRIVATE-FIXTURE.\nVisit https://example.invalid/private-link",attachment=True))
        captured=[]
        fake_provider(result(),captured)(m,"key",[])
        payload=captured[0]["input"]
        for private in ("PRIVATE-FIXTURE","private-link","offline attachment","Flyer.pdf"):
            self.assertNotIn(private,payload)

if __name__=="__main__":
    unittest.main(verbosity=2)
