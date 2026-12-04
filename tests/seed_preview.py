"""Create anonymous, isolated data for the headless UI and portable-package test."""
from pathlib import Path
from datetime import date
import sys
sys.path.insert(0,str(Path(__file__).parent))
from test_calendar import Store, message, invite, analyze, read_mail, result, ACCOUNT

s=Store(Path(sys.argv[1])/"calendar.sqlite")
def meeting(n,title,cal):
    raw=message(n,title,"",cal)
    i=s.ingest(raw,ACCOUNT)
    facts,info=analyze(read_mail(raw),"")
    s.apply(i,facts,info,when="2026-12-01T10:00")
meeting(1,"Rücksprache FA",invite())
meeting(2,"Rücksprache FA",invite("20261208T143000","20261208T153000",1))
raw=message(3,"FA-Vortrag · Forschungsarbeit","Datum: Donnerstag 10.12.2026\nUhrzeit: 13:15 Uhr\nOrt: Raum A")
i=s.ingest(raw,ACCOUNT)
facts,info=analyze(read_mail(raw),"")
s.apply(i,facts,info)
s.edit({"title":"Literaturrecherche","start":"2026-12-09T10:00","end":"2026-12-09T11:30","location":"Universitätsbibliothek"})
m=s.ingest(message(4,"Termin für die Besprechung","Passt Ihnen Freitag um 10 Uhr oder um 14 Uhr?"),ACCOUNT)
future=date.today().year+1
s.apply(m,result("proposal",options=[f"{future}-12-10T10:00",f"{future}-12-10T14:00"],quote="10 Uhr oder um 14 Uhr?"))
m=s.ingest(message(5,"Einladung zur Weihnachtsfeier","Beginn um 17:30 Uhr in Raum B.",attachment=True),ACCOUNT)
s.apply(m,result("optional",options=["2026-12-10T17:30"],deadline="2026-11-23",location="Raum B"))

# A long inbox exercises reading position when an optional event leaves the list.
for number in range(50):
    mid=s.ingest(message(100+number,f"Campus notice {number:02}","Campus news"),ACCOUNT)
    if number==24:
        s.apply(mid,result("optional",options=["2026-12-09T15:00"]))
    else:
        s.apply(mid,result("notice"))

with s.db(True) as db:
    db.execute("""INSERT INTO remote_mail(mail_id,opened) SELECT id,CASE WHEN state='pending'
        OR subject IN ('Campus notice 24','Einladung zur Weihnachtsfeier','FA-Vortrag · Forschungsarbeit')
        THEN 'unread' ELSE 'done' END FROM mail""")
