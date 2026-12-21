"""UI smoke test uses the actual configured warehouse; no mocked records."""
from pathlib import Path
from streamlit.testing.v1 import AppTest
app=Path(__file__).resolve().parents[1]/'app.py'
a=AppTest.from_file(str(app),default_timeout=120).run()
assert not a.exception,a.exception
assert len(a.date_input)==1,'Warehouse must be loaded before UI integration testing'
for page in ['Обзор','Выпуск','ТОиР','Режим и IIoT','Риск отказа','Качество','Хронология','Безопасность','ESG','Качество данных']:
 a.radio[0].set_value(page).run();assert not a.exception,[e.message for e in a.exception]
 assert not a.error,[e.value for e in a.error]
 print('PASS UI',page,flush=True)
