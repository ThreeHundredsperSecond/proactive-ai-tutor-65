# Запуск отдельного стенда B4 в Linux или WSL

[README модуля, результаты и подключение к API](../../app/diagnosis/README.md)

## Окружение

Из корня репозитория в Bash с Python 3.12 и uv. Для контейнера потребуется Docker Engine с Compose и доступ к команде docker.

```bash
uv sync --locked
source .venv/bin/activate
bash app/diagnosis/verify.sh --offline
```

Можно активировать готовое окружение через `source ~/code/cp4-env/bin/activate`. Переменная CP4_PYTHON позволяет выбрать другой интерпретатор.

## Локальная Qwen

Нужен сервер с /v1/models и /v1/chat/completions. По умолчанию используется http://127.0.0.1:18094/v1/. Для другого сервера укажите QWEN_BASE_URL и QWEN_MODEL из списка моделей. При одной модели ID определяется автоматически.

Для существующей установки в WSL скрипт serve.sh ожидает ~/.local/bin/llama и оба файла GGUF Qwen4-35B-A3B-UD-IQ3_S в ~/models/Qwen4-35B-A3B-UD-IQ3_S. Веса в репозиторий не входят. Проверено на RTX 3060 12 ГБ с контекстом 16384 и одним слотом. При выключенной модели выполните в отдельном терминале:

```bash
bash app/diagnosis/stand/serve.sh
```

После загрузки модели запустите стенд. Порт 8000 занимает и основной сервис, поэтому сначала остановите его командой docker compose down. Контейнер использует Linux host networking и слушает 127.0.0.1:8000 с UID 10001. При необходимости запускайте docker.sh через sudo bash.

```bash
bash app/diagnosis/stand/docker.sh local
curl -fsS http://127.0.0.1:8000/info
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/tasks
curl -i http://127.0.0.1:8000/forward -H 'Content-Type: application/json' --data-binary @app/diagnosis/stand/attempt.json
bash app/diagnosis/verify.sh
```

Если API ещё запускается, повторите /health после старта. Swagger доступен по адресу http://127.0.0.1:8000/docs. Для исправления передайте previous_attempt_id из ответа по той же задаче. Связи попыток живут до перезапуска. В стенде нет JWT и постоянной истории.

## Яндекс AI Studio

Скопируйте шаблон в корень один раз, сохраняя существующий .env. Заполните YANDEX_FOLDER_ID, YANDEX_MODEL (например qwen4-35b-a3b) и YANDEX_API_KEY. Секреты остаются в .env и окружении контейнера. Не публикуйте вывод docker inspect. Последняя команда отправит в Яндекс девять запросов с условием, разбором и текстом решения, они могут быть платными.

```bash
cp -n app/diagnosis/stand/.env.example .env
# Заполните .env перед запуском
bash app/diagnosis/stand/docker.sh yandex
curl -fsS http://127.0.0.1:8000/health
bash app/diagnosis/verify.sh --provider yandex
```

Проверка /health получает список моделей без генерации. Облачный прогон отправляет в Яндекс условие, разбор и текст решения. Каждый из девяти запросов может тарифицироваться. Параметр --repeat N умножает число запросов на N. Команда docker.sh local возвращает локальный режим, docker.sh down останавливает стенд. Аргумент скрипта задаёт провайдера явно.

## Интерпретация результатов

Скрипт сохраняет один JSON на прогон. client_ms измеряется от отправки до чтения ответа. app_ms измеряет обработку в FastAPI, diagnosis_ms включает вызов модели и проверку результата. Два последних времени передаются в Server-Timing. Они вложены друг в друга. Квантили вычислены линейной интерполяцией.

Условие 2D920F взято из data/fipi/2026-10-31-profile/tasks/2D920F.json. Разбор и аудит из data/annotation/runs/2026-11-08-fipi-team-ThreeHundredsperSecond-50/raw/{author,auditor}/2D920F.json. В stand/catalog.py сокращены формулы и подготовлены подсказки. Для s1 и s3 подтверждены power_laws и linear_equation. Для s2 метка отсутствует. Две дополнительные задачи demo-01 и demo-02 созданы для стенда.
