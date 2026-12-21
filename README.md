
# Dashboard

Платформа паспорта оборудования запускается командой `sh lakehouse/start.sh`. Исходные CSV входят в репозиторий. [Архитектура и запуск платформы](lakehouse/README.md)

Минимальная заготовка Streamlit с боковым меню и пустой рабочей областью.

## Установка

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Перед использованием

Необходимо создать папку data и перенести данные из архива недели 15.
Для страниц ESG в `data/` нужны три файла: `DM_FEP.EN_EFF_ENERGY_CAPACITY_INDEX.csv`,
`DM_FEP.EN_EFF_CONS_NORM.csv`, `PRE_DM_P2P.ECOLOGY_METRICS.csv`.
