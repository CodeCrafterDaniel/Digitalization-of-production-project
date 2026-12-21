import sys
from pathlib import Path
import unittest
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dashboard.metrics import production_kpi,repair_kpi,esg_metrics
from dashboard.repository import Repository,Settings,query

class Metrics(unittest.TestCase):
 def test_missing_plan_does_not_inflate_execution(self):
  d=pd.DataFrame({'actual_t':[90,1000],'operational_plan_t':[100,None],'missing_plan_rows':[0,1]})
  self.assertEqual(production_kpi(d)['execution'],90)
 def test_null_output_is_not_zero_intensity(self):
  d=pd.DataFrame({'actual_kwh_per_t':[None,120],'plan_at_actual_kwh_per_t':[100,100]})
  r=esg_metrics(d,'plan_at_actual_kwh_per_t')
  self.assertTrue(pd.isna(r.iloc[0].deviation_pct));self.assertAlmostEqual(r.iloc[1].deviation_pct,20)
 def test_done_and_cancelled_not_backlog(self):
  d=pd.DataFrame({'status_code':['DONE','CANCELLED','WAITING_MATERIALS'],'planned_work_hours':[8,9,3]})
  self.assertEqual(repair_kpi(d)['backlog'],1);self.assertEqual(repair_kpi(d)['planned_hours'],3)
 def test_load_switch_rejected(self):
  repo=Repository(executor=lambda *_:pd.DataFrame({'load_id':['new']}))
  with self.assertRaises(RuntimeError):repo.assert_load('old')
 def test_multiple_active_deliveries_rejected(self):
  repo=Repository(executor=lambda *_:pd.DataFrame({'load_id':['one','two']}))
  with self.assertRaises(ValueError):repo.active_load()
 def test_parameters_separate_from_sql(self):
  calls=[]
  def executor(settings,sql,params):calls.append((sql,params));return pd.DataFrame()
  repo=Repository(executor=executor);asset="E-204' OR 1=1 --";repo.read('scores',['load',asset,asset,'2026-10-01','2026-12-31'])
  self.assertNotIn(asset,calls[0][0]);self.assertEqual(calls[0][1][1],asset)
 def test_no_password_over_plain_http(self):
  with self.assertRaises(ValueError):query(Settings(password='unit-test-value'),'SELECT 1')

if __name__=='__main__':unittest.main()
