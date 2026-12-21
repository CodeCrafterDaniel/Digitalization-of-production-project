
# Dashboard

Платформа паспорта оборудования запускается командой `sh lakehouse/start.sh`. Исходные CSV входят в репозиторий. [Архитектура и запуск платформы](lakehouse/README.md)

Минимальная заготовка Streamlit с боковым меню и пустой рабочей областью.

## Установка

```bash
python3 lakehouse/init_env.py
docker compose build --no-cache app
docker compose --profile tools build --no-cache tools
docker compose up -d
docker compose --profile tools run --rm tools load
docker compose --profile tools run --rm tools publish
docker compose --profile tools run --rm tools verify
docker compose up -d app
```

## Запуск

```bash
docker compose up -d
```