# Диагностика решения · ЧП4

Модуль проверяет одну попытку ученика. На вход получает серверную карточку задачи и свободный текст решения. Возвращает вердикт, подсказку или уточнение, номер ошибочного шага и предполагаемый навык, если их удалось определить.

## Что проверили

Один и тот же [промпт cp4-local-v1](prompts/cp4-local-v1.txt) и [девять сценариев](tests/forward_cases.json) прошли через POST /forward на двух провайдерах. В таблице приведено время ожидания клиента в секундах. Ссылки открывают полные JSON с входами, ожидаемыми и фактическими ответами.

| Qwen4 35B-A3B | pytest | HTTP | Среднее | Медиана | P95 | Первый запрос |
|---|---:|---:|---:|---:|---:|---:|
| [Локально, IQ3_S](results/local.json) | 48/48 | 9/9 | 3,700 | 3,562 | 4,157 | 3,510 |
| [Яндекс AI Studio](results/yandex.json) | 48/48 | 9/9 | 1,429 | 0,426 | 5,956 | 9,589 |

Проверили полное решение, ошибку в начале и конце, неполное решение, ответ без объяснений, другой верный способ, угаданный ответ, попытку подменить инструкцию и исправление после подсказки. В последнем запросе передали ID попытки с ошибкой. Отказ провайдера проверили отдельно в pytest с имитацией HTTP 503.

Во всех девяти случаях ответы сервиса совпали по всем полям кроме ID попытки. Подсказку и навык код берёт из карточки. Сырые ответы LLM не сравнивали. У Яндекса восемь запросов заняли 0,31–0,51 с, первый занял 9,59 с. Причину задержки не устанавливали. По одному прогону на провайдера можно проверить работу цепочки. Для оценки качества модели и задержек под нагрузкой данных мало.

## Как подключить к общему FastAPI

1. В lifespan создайте один клиент. Храните сервис в app.state и передавайте через Depends. При локальном запуске без QWEN_MODEL вызов ready() определяет ID единственной доступной модели. Если модель ещё загружается, повторите проверку при следующем запросе.
2. Обработчик Богдана проверяет JWT, владельца previous_attempt_id и совпадение задачи. Из каталога Салмана получает TaskReference с task_id, condition, steps и необязательным numeric_answer. В каждом Step нужны id, result, hint и при наличии подтверждённый skill_id. Ученик передаёт только текст решения и идентификаторы.
3. Вызовите diagnose. Недоступность или ModelUnavailable означает HTTP 503 model_unavailable без записи попытки. Проверьте готовность из общего /health.
4. Соберите ответ по [контракту](../../docs/checkpoint-4/api.md). Общий сервис отвечает за attempt_id, action, next_task_id и запись попытки с duration_ms в БД.

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from app.diagnosis import configured_service, ModelUnavailable, TaskReference

@asynccontextmanager
async def lifespan(app: FastAPI):
    service = configured_service()
    async with service.client:
        app.state.diagnosis = service
        yield

def get_diagnosis(request: Request):
    return request.app.state.diagnosis

async def check_attempt(service, task: TaskReference, solution: str):
    try:
        if not service.model and not await service.ready():
            raise ModelUnavailable()
        return await service.diagnose(task, solution)
    except ModelUnavailable:
        raise HTTPException(503, "model_unavailable") from None
```

В существующий lifespan добавьте блок создания сервиса. В параметрах обработчика используйте `service = Depends(get_diagnosis)`. В примере показано преобразование исключения в HTTP-статус. Формат тела ошибки задаёт общий обработчик команды.

| verdict | Действие общего сервиса |
|---|---|
| incorrect | hint, вернуть подсказку и сохранить предполагаемый навык |
| uncertain | clarify, попросить пояснение |
| correct | Передать поиску условие и последний известный навык из цепочки. При наличии задачи вернуть practice, при пустой выдаче complete |

Модель получает условие, текст текущей попытки и действия эталона с ID. История, подсказки и метки скрыты. Модель возвращает цитату и ID действия. Код проверяет цитату и выбирает подсказку из карточки. Номер шага ученика доступен при явной последовательной нумерации и уникальной цитате. Числовая сверка поддерживает конечное десятичное значение после «Ответ:» или «x=». При противоречии с положительным вердиктом сервис запрашивает уточнение.

## Как тестировать без ключей

[StubDiagnosis](tests/stub.py) подставляется в тестах через dependency_overrides. Тест задаёт результат. Пустой конструктор имитирует недоступную модель. Заглушка не включается автоматически при сбое. Реальные провайдеры в [provider.py](provider.py) — local и yandex.

```python
from app.diagnosis import DiagnosisResult
from app.diagnosis.tests.stub import StubDiagnosis

stub = StubDiagnosis(DiagnosisResult(
    verdict="incorrect", message="Проверь знак показателя.",
    first_error_step=1, suggested_skill_id="power_laws",
))
app.dependency_overrides[get_diagnosis] = lambda: stub
# Выполните запрос через TestClient, затем снимите подмену в teardown.
app.dependency_overrides.pop(get_diagnosis)
```

Для тестов без ключа оставьте LLM_PROVIDER=local. В примере lifespan соединение с моделью открывается только при вызове клиента. Если тестируете автономный стенд, его собственные тесты используют [MockTransport](tests/test_preview.py).

## Структура и запуск

| Путь | Назначение |
|---|---|
| [service.py](service.py), [provider.py](provider.py), [prompts/](prompts/) | Диагностика, выбор сервера и промпт |
| [tests/](tests/) | Тесты, заглушка и HTTP-сценарии |
| [stand/](stand/) | Отдельный FastAPI, три карточки и Docker для ручной проверки. JWT, БД и E5 здесь отсутствуют |
| [results/](results/) | Два сохранённых прогона для ревью |
| reports/ | Новые локальные отчёты, исключённые из Git |

Команды выполняются из корня репозитория в Bash. [Подготовка окружения, запуск Qwen и curl](../../docs/checkpoint-4/diagnosis-local.md).

```bash
bash app/diagnosis/verify.sh --offline
bash app/diagnosis/stand/docker.sh local
curl -fsS http://127.0.0.1:8000/health
bash app/diagnosis/verify.sh
```

Дождитесь готовности API и модели. Первый запуск verify проверяет pytest без генерации, последний добавляет HTTP-сценарии. В режиме yandex нужен явный флаг --provider yandex. Для общего проекта достаточно подключить модуль, запускать второй FastAPI не требуется.

Каждый запуск создаёт reports/<UTC>.json. В pytest хранятся результаты отдельных тестов, в integration_tests — сводка, в cases — запросы, ожидания, ответы и времена. Поле latency_ms содержит статистику по ответам HTTP 200. Ручной вызов Swagger не создаёт отчёт. Тестовые запросы, технические отчёты и история учеников хранятся отдельно.

Совместная проверка впереди. С Салманом нужно проверить карточки и цепочку от ошибки до следующей задачи, с Богданом и Александром — работу общего /forward с авторизацией и историей.
