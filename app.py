"""Equipment passport backed exclusively by the team's Trino lakehouse."""
import os
from datetime import date
import pandas as pd
import altair as alt
import streamlit as st
from dashboard.repository import Repository, Settings
from dashboard.metrics import production_kpi, repair_kpi, esg_metrics

alt.data_transformers.disable_max_rows()
st.set_page_config(page_title='Контур · Паспорт оборудования',layout='wide')
st.markdown('''<style>.block-container{padding:1.1rem 1.6rem .4rem;max-width:1800px}h1{font-size:1.65rem!important;padding:0!important}h3{font-size:1.05rem!important}[data-testid="stVerticalBlock"]{gap:.5rem}[data-testid="stMetric"]{border:1px solid #39414b;border-radius:8px;padding:.55rem}[data-testid="stMetricValue"]{font-size:1.6rem}header[data-testid="stHeader"]{display:none}[data-testid="stSidebarUserContent"]{padding-top:1rem}section[data-testid="stSidebar"] h1{font-size:1.25rem!important}section[data-testid="stSidebar"]{min-width:225px!important;width:225px!important}</style>''',unsafe_allow_html=True)
settings=Settings.from_env()
# Streamlit secrets override env when explicitly configured; no secrets are shown in errors.
try:
    secret=st.secrets.get('trino',{})
    if secret:settings=Settings(str(secret.get('host',settings.host)),int(secret.get('port',settings.port)),str(secret.get('user',settings.user)),str(secret.get('scheme',settings.scheme)),str(secret.get('password',settings.password)))
except st.errors.StreamlitSecretNotFoundError:pass
repo=Repository(settings)
@st.cache_data(ttl=60,show_spinner=False,max_entries=128)
def fetch(config,name,params):
    return Repository(config).read(name,list(params))
def read(name,params):return fetch(settings,name,tuple(params))
def fmt(v,d=1):
    if v is None or pd.isna(v):return '—'
    return f'{float(v):,.{d}f}'.replace(',',' ').replace('.',',')
def tiles(items):
    for c,(k,v) in zip(st.columns(len(items)),items):c.metric(k,v)
def plot(df,x,ys,title):
    if df.empty:st.info('В выбранном периоде нет данных.');return
    data=df[[x]+ys].copy()
    for key in ys:data[key]=pd.to_numeric(data[key],errors='coerce')
    data=data.melt(id_vars=x,var_name='Ряд',value_name='Значение')
    data['Ряд']=data['Ряд'].replace({'actual_t':'Факт, т','operational_plan_t':'Оперативный план, т','business_plan_t':'Бизнес-план, т','actual_kwh_per_t':'Факт, кВт·ч/т','selected_norm':'Норма, кВт·ч/т','reading':'Показание','critical_high':'Верхняя граница','critical_low':'Нижняя граница','result':'ПТР','control_low':'Нижняя граница','control_high':'Верхняя граница'})
    st.altair_chart(alt.Chart(data).mark_line(point=len(df)<40).encode(x=alt.X(x+':T',title=None),y=alt.Y('Значение:Q',title=None,scale=alt.Scale(zero=False)),color='Ряд:N',tooltip=[x+':T','Ряд:N','Значение:Q']).properties(height=220,title=title),width='stretch')
@st.dialog('Подробные данные',width='large')
def table(df):
    st.dataframe(df,height=400,width='stretch')
    st.download_button('Скачать аналитический CSV',df.to_csv(index=False).encode('utf-8-sig'),'passport.csv','text/csv')
def more(df):
    if st.button('Таблица и выгрузка'):table(df)

def app():
    with st.sidebar:
        st.title('Паспорт оборудования');st.caption('Трек A · EXT-02')
        page=st.radio('Раздел',['Обзор','Выпуск','ТОиР','Режим и IIoT','Риск отказа','Качество','Хронология','Безопасность','ESG','Качество данных'],label_visibility='collapsed')
        if st.button('Обновить из базы'):fetch.clear()
    try:
        load_id=repo.active_load()
        equipment=read('equipment',[load_id]);period=read('period',[load_id]*3)
    except Exception:
        st.title('Паспорт оборудования')
        st.error('Не удалось прочитать активную поставку Trino. Данные старой версии не подставляются.')
        st.info('Запустите lakehouse/start.sh или укажите TRINO_HOST и TRINO_PORT базы команды. По умолчанию: 127.0.0.1:8081. Настройка подключения — в README.')
        return
    if period.empty or pd.isna(period.iloc[0].first_date):
        st.warning('В базе нет временного диапазона. Проверьте загрузку источников.');return
    first=pd.Timestamp(period.iloc[0].first_date).date();last=pd.Timestamp(period.iloc[0].last_date).date()
    with st.sidebar:
        codes=equipment.asset_code.dropna().unique().tolist()
        asset=st.selectbox('Актив',['Все']+codes,index=(codes.index('E-204')+1 if 'E-204' in codes else 0))
        dates=st.date_input('Период',(first,last),min_value=first,max_value=last)
        st.caption('Trino · поставка '+load_id[:16])
    if len(dates)!=2:st.info('Выберите начало и конец периода.');return
    start,end=map(str,dates)
    base=[load_id,asset,asset,start,end]
    st.title(page+' · '+('Линия EXT-02' if asset=='Все' else asset))
    st.caption(f'{start} — {end} · источник: Iceberg / Trino · {load_id[:12]}')
    if page in ['Обзор','Выпуск']:
        unit='EXT-02'
        if page=='Выпуск':unit=st.selectbox('Установка',['EXT-02','Все','EXT-01','POLY-01','SSP-01','GRAN-01'])
        df=read('production',[load_id,start,end,unit,unit]);k=production_kpi(df)
        tiles([('Выпуск, т',fmt(k['actual'])),('Оперативный план, т',fmt(k['plan'])),('Выполнение, %',fmt(k['execution'])),('Строк без плана',k['missing'])])
        if page=='Обзор':
            left,right=st.columns([1.4,1])
            with left:
                daily=df.groupby('production_date',as_index=False)[['actual_t','operational_plan_t']].sum(min_count=1);plot(daily,'production_date',['actual_t','operational_plan_t'],'Выпуск EXT-02')
            with right:
                attention=read('attention',[load_id,asset,asset]);st.subheader('Очередь внимания · текущий срез')
                st.dataframe(attention[['asset_code','signal_type','priority','risk_score']].head(5),hide_index=True,height=215,width='stretch')
            st.caption('План-факт относится к линии EXT-02, а не отдельному аппарату. Очередь — текущий срез всей поставки, не исторический статус выбранных дат.')
        else:
            daily=df.groupby('production_date',as_index=False)[['actual_t','operational_plan_t','business_plan_t']].sum(min_count=1);plot(daily,'production_date',['actual_t','operational_plan_t','business_plan_t'],'Факт и два вида плана')
            st.caption('Выполнение: сумма факта / сумма оперативного плана на сопоставимых строках; пустой план не заменяется нулём.')
        more(df)
    elif page=='ТОиР':
        df=read('repairs',base);k=repair_kpi(df)
        tiles([('Нарядов',k['total']),('Бэклог',k['backlog']),('Закрыто',k['closed']),('План работы бэклога, ч',fmt(k['planned_hours']))])
        a,b=st.columns(2)
        with a:
            if not df.empty:
                counts=df.status_code.value_counts().rename_axis('Статус').reset_index(name='Нарядов')
                st.altair_chart(alt.Chart(counts).mark_bar().encode(y=alt.Y('Статус:N',title=None),x='Нарядов:Q').properties(height=220,title='Статусы выбранных нарядов'),width='stretch')
        with b:
            st.subheader('Приоритетные работы');st.dataframe(df.sort_values(['priority','planned_start'])[['repair_id','asset_code','status_code','material_date_check']].head(5),hide_index=True,height=215,width='stretch')
        st.caption('Фильтр — плановое начало ремонта. material_date_check — проверка дат потребности, не доказательство физического наличия ЗИП. MTTR без меток работы не рассчитывается.')
        more(df)
    elif page=='Режим и IIoT':
        df=read('sensors',base);ev=read('events',base)
        sensors=df.sensor_id.dropna().unique().tolist()
        if not sensors:st.info('Для этого актива и периода нет показаний.');return
        sensor=st.selectbox('Сенсор',sensors,index=sensors.index('20411') if '20411' in sensors else 0);df=df[df.sensor_id==sensor]
        tiles([('Часовых интервалов',len(df)),('Событий режима',len(ev)),('Мин. среднее',fmt(df.reading.min())),('Макс. среднее',fmt(df.reading.max()))])
        plot(df,'sampled_at',['reading','critical_high','critical_low'],str(df.iloc[0].sensor_name)+' · '+str(df.iloc[0].unit))
        st.caption('График — часовые средние из базы; они не предназначены для поиска коротких перегревов. Статические границы относятся к исходной настройке и требуют учёта марки.')
        more(df)
    elif page=='Риск отказа':
        df=read('scores',base);threshold=st.select_slider('Порог',options=[.05,.1,.103,.15,.2,.5],value=.103)
        if df.empty:st.info('Нет валидных прогнозов в выбранном срезе.');return
        tiles([('Валидных прогнозов',len(df)),('Точек выше порога',int((df.score>=threshold).sum())),('Активов с тревогой',df.loc[df.score>=threshold,'asset_code'].nunique()),('Максимум скора',fmt(df.score.max(),3))])
        # Keep devices separate: a line for each asset, not interleaved scores.
        dd=df.copy();dd['score']=pd.to_numeric(dd.score);chart=alt.Chart(dd).mark_line().encode(x=alt.X('measured_at:T',title=None),y=alt.Y('score:Q',title=None),color='asset_code:N',tooltip=['asset_code','measured_at:T','score'])
        line=alt.Chart(pd.DataFrame({'threshold':[threshold]})).mark_rule(strokeDash=[4,4],color='#e65b63').encode(y='threshold:Q')
        st.altair_chart((chart+line).properties(height=220),width='stretch')
        st.caption('Только is_valid и failure_risk_14d. Число точек тревоги не равно числу отказов или ложных выездов. Порог 0,103 — учебная константа; старые потери сентября на новую поставку не переносятся.')
        more(df)
    elif page=='Качество':
        df=read('quality',[load_id,start,end]);st.caption('Приёмочные данные всей линии EXT-02: привязка к отдельному аппарату в этой витрине не задана.')
        final=df[df.sample_point=='FINAL'].copy();outside=(pd.to_numeric(final.result)<pd.to_numeric(final.control_low))|(pd.to_numeric(final.result)>pd.to_numeric(final.control_high))
        tiles([('Финальных проб',len(final)),('Вне коридора',int(outside.sum())),('Без границ',int(final[['control_low','control_high']].isna().any(axis=1).sum())),('Решение не released',int((final.recorded_decision!='released').sum()))])
        plot(final,'sampled_at',['result','control_low','control_high'],'ПТР и границы версии спецификации')
        st.caption('Показывается решение источника; нахождение в коридоре не создаёт разрешение автоматически. core исключает отменённые и неповеренные пробы: их отсутствие не означает отсутствие ошибок в raw.')
        more(df)
    elif page=='Хронология':
        axis=st.selectbox('Шкала времени',['Источник','UTC'])
        df=read('timeline',[load_id,asset,asset,start,end,axis,axis])
        tiles([('Событий',len(df)),('Типов',df.event_kind.nunique()),('Активов',df.asset_code.nunique()),('Шкала',axis)])
        st.dataframe(df[['event_kind','started_at','ended_at','summary']].head(6),hide_index=True,height=260,width='stretch')
        st.caption('Время источника и UTC показаны раздельно: часовой пояс локальных меток не предполагается. При выборе актива события без аппаратной привязки не включаются. Полный реестр доступен отдельно.')
        more(df)
    elif page=='Безопасность':
        df=read('permits',base)
        tiles([('Допусков',len(df)),('Видов работ',df.work_type.nunique()),('Нет окончания',int(df.ended_at_utc.isna().sum())),('Некорректных окон',int((df.ended_at_utc<df.started_at_utc).sum()))])
        st.dataframe(df[['permit_number','asset_code','work_type','permit_status','started_at_utc','ended_at_utc']].head(5),hide_index=True,height=225,width='stretch')
        st.caption('Все даты этого раздела — UTC, включая фильтр. ФИО бригадира не запрашивается. Доступ к SQL-базе должен обеспечиваться ролью чтения; UI-фильтр не является авторизацией.')
        more(df)
    elif page=='ESG':
        objects=read('energy_objects',[load_id]).production_name.tolist();preferred=next((i for i,o in enumerate(objects) if asset!='Все' and o.endswith(' '+asset)),objects.index('Линия EXT-02') if 'Линия EXT-02' in objects else 0)
        c=st.columns(2);obj=c[0].selectbox('Объект',objects,index=preferred);basis=c[1].selectbox('База нормы',['План на фактический выпуск','Бизнес-план'])
        norm='plan_at_actual_kwh_per_t' if basis.startswith('План на') else 'business_plan_kwh_per_t'
        df=esg_metrics(read('esg',[load_id,obj,start,end]),norm)
        if df.empty:st.info('В выбранном периоде нет месячных строк ESG.');return
        last=df.iloc[-1]
        tiles([('Последний месяц',str(last.period_month)),('Расход, кВт·ч/т',fmt(last.actual_kwh_per_t)),('Норма, кВт·ч/т',fmt(last.selected_norm)),('Отклонение, %',fmt(last.deviation_pct)),('Красных месяцев',int(df.alert.sum()))])
        a,b=st.columns([1.3,1])
        with a:plot(df,'period_month',['actual_kwh_per_t','selected_norm'],'Удельный расход и выбранная норма')
        with b:
            eco=read('ecology',[load_id,obj,start,end]);st.subheader('Экология · последний месяц')
            if not eco.empty:
                eco=eco[eco.period_month==eco.period_month.max()];st.dataframe(eco[['metric_name','co2_source','actual_value','plan_value','unit']].head(5),hide_index=True,height=220,width='stretch')
            else:st.info('Нет экологической строки для выбранного объекта.')
        st.caption('Расход аппарата — аллокация витрины, не отдельный счётчик. Нулевой выпуск даёт пропуск удельного расхода. Линия и аппараты не суммируются; неоднозначный benchmark не используется как физическая норма.')
        more(df)
    else:
        df=read('dq',[load_id]);tiles([('Проверок',len(df)),('Прошло',int((df.status=='Success').sum())),('Не прошло',int((df.status!='Success').sum())),('Поставка',load_id[:8])])
        st.dataframe(df[['table_name','check_name','failed_rows','status']].head(6),hide_index=True,height=255,width='stretch')
        st.caption('Последний результат каждого теста в активной поставке. Свежесть — относительно периода поставки, а не даты компьютера. При смене поставки обновите экран.')
        more(df)
    repo.assert_load(load_id)

try:app()
except Exception:
    st.error('Не удалось завершить запрос к базе. Проверьте доступность Trino и активную поставку, затем обновите экран. Частичный результат не используйте для решения.')
