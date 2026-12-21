"""Pure metrics over already filtered warehouse rows."""
import pandas as pd

def production_kpi(df):
    actual=pd.to_numeric(df.actual_t,errors='coerce');plan=pd.to_numeric(df.operational_plan_t,errors='coerce')
    paired=plan.notna() & actual.notna()
    denominator=plan[paired].sum()
    return {'actual':actual.sum(min_count=1),'plan':plan.sum(min_count=1),
            'execution':100*actual[paired].sum()/denominator if denominator>0 else None,
            'missing':int(pd.to_numeric(df.missing_plan_rows,errors='coerce').fillna(0).sum())}

def esg_metrics(df,base):
    result=df.copy()
    actual=pd.to_numeric(result.actual_kwh_per_t,errors='coerce')
    norm=pd.to_numeric(result[base],errors='coerce')
    result['selected_norm']=norm
    result['deviation_pct']=100*(actual/norm.where(norm>0)-1)
    result['alert']=result['deviation_pct']>5
    return result

def repair_kpi(df):
    backlog=df.status_code.isin(['CREATED','ASSIGNED','WAITING_MATERIALS'])
    return {'total':len(df),'backlog':int(backlog.sum()),'closed':int((df.status_code=='CLOSED').sum()),
            'planned_hours':pd.to_numeric(df.loc[backlog,'planned_work_hours'],errors='coerce').sum(min_count=1)}
