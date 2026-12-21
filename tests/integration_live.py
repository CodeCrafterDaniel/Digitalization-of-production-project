"""Run explicitly against a started, loaded Trino database."""
import sys,json
from pathlib import Path
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dashboard.repository import Repository
r=Repository();load=r.active_load();period=r.read('period',[load]*3).iloc[0]
start=str(period.first_date);end=str(period.last_date)
asset='E-204';obj='Линия EXT-02'
cases={'equipment':[load],'production':[load,start,end,'EXT-02','EXT-02'],
'attention':[load,asset,asset],'repairs':[load,asset,asset,start,end],
'scores':[load,asset,asset,start,end],'sensors':[load,asset,asset,start,end],
'events':[load,asset,asset,start,end],'quality':[load,start,end],
'esg':[load,obj,start,end],'energy_objects':[load],
'ecology':[load,obj,start,end],'permits':[load,asset,asset,start,end],'dq':[load],'timeline':[load,asset,asset,start,end,'Источник','Источник']}
report={'load_id':load,'period':[start,end],'queries':{}}
for name,params in cases.items():
 df=r.read(name,params);report['queries'][name]={'rows':len(df),'columns':list(df.columns)}
 if name in ['production','repairs','scores','sensors','quality','esg','permits','dq']:assert not df.empty,name
 print('PASS',name,len(df),flush=True)
r.assert_load(load)
(Path(__file__).resolve().parent/'live_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print('PASS consistent load',load)
