# Справочный чат по применению лекарств при хронической болезни почек

Третья практическая работа сервиса «ИИ клинический фармаколог». Из первой работы используется инструкция DailyMed. Из второй взяты калькулятор рСКФ CKD-EPI 2021 и подключение к внешнему PubMed MCP. Для расчёта используйте вымышленные данные. Чат предназначен для справки, клинические решения в нём не принимаются.

## Запуск третьей работы

Требуется Python 3.11+. Для поиска инструкций требуется Node.js 22+ в PATH и сетевой доступ к RxNorm и DailyMed. Запустите [Ollama](https://ollama.com/download) и один раз загрузите модель командой `ollama pull qwen2.5:7b`. В корне репозитория выполните:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run practice3/app.py --server.address 127.0.0.1 --server.port 8501
```

Откройте <http://localhost:8501/>. Перед запуском остановите другие экземпляры Streamlit на этом порту.

| Требование | Как проверить |
|---|---|
| Чат, история, ответ, фрагменты с ID, источником и версией | После поиска приложение показывает панель «Найденные фрагменты». Сформулированный моделью ответ появляется под ней со ссылками на источники. |
| 2–3 документа, чанкирование, эмбединги, векторный поиск | Инструкция DailyMed к метформину, глава о лекарствах KDIGO 2024 и архивное положение KDIGO 2012. `build_index` хранит векторы в SQLite, `search` ранжирует их по косинусному сходству. Порог доступен в боковой панели. |
| Архив находится и исключается из ответа | Вопрос «Как учитывают функцию почек при дозировании лекарств при ХБП?» находит обе редакции KDIGO. В ответе используется только актуальная. |
| Ответ с проверяемыми ссылками | Qwen получает содержимое найденных актуальных фрагментов, подходящих к вопросу, и формулирует ответ. Фрагменты с числовыми порогами передаются в виде краткого изложения из того же фрагмента. Точные значения видны в панели поиска. Для каждого абзаца модель возвращает ID источника. Скрипт `check-citations/scripts/check.py` проверяет ссылки до показа. |
| Тревожный признак, выход за тему и отсутствие данных | Статус показывает причину и шаг остановки. Ответ «Нет в базе» формируется в самом приложении. |
| Harness, права и трасса | `practice3/policy.json` задаёт права, реестр валидирует аргументы, цикл ограничен 12 шагами. Подтверждение возобновляет тот же вызов. JSONL доступен в интерфейсе. В трассу попадают только разрешённые поля, без текста вопроса и внешних документов. |
| Два Agent Skills | `scope-check` и `check-citations`. Метаданные открываются при просмотре каталога, инструкции читаются при вызове, скрипты работают в пределах своего каталога. |
| Локальный расчёт рСКФ через MCP | Отправьте в чате «Рассчитай рСКФ: возраст 67; пол мужской; креатинин 1,5 мг/дл» и подтвердите параметры. Harness вызовет `calculate_egfr` через stdio. Число с единицей измерения будет видно в диалоге, вызов — в JSONL. |
| Поиск инструкций через MCP | Напишите «Что известно о метформине 500 мг при ХБП?», нажмите «Открыть инструкцию» рядом с распознанным названием и подтвердите поиск. Словарь распознаёт действующие вещества и отдельные торговые названия. Если RxNorm предложит несколько записей, уточните форму или отправьте «Найди инструкцию: RxCUI 860975» с нужным кодом из списка. `find_drug_label` возвращает до пяти инструкций DailyMed по выбранному RxCUI с SET ID и ссылками. Результат вызова виден в JSONL. |
| Внешний PubMed MCP | После «Нет в базе» по вопросу в рамках темы покажите запрос и нажмите «Найти публикации в PubMed». Например, задайте вопрос о глифлозинах при ХБП на диализе. Локальный словарь собирает запрос без исходного текста. Показывается до пяти рекомендаций, систематических обзоров или метаанализов по релевантности. При нуле предлагается переформулировать вопрос. Выдача не меняет справочный ответ и корпус. |

---

## Предыдущие части проекта

Учебная мультиагентная система с двумя локальными интерфейсами:

- web-приложение RxNorm + DailyMed: <http://127.0.0.1:4173/>;
- MCP-лаборатория с `stdio`, Streamable HTTP/SSE и удалённым PubMed MCP, выбранным из каталога Glama.

Оба интерфейса работают без языковой модели. Клинические калькуляторы детерминированы, а сведения о лекарствах поступают из [RxNorm](https://lhncbc.nlm.nih.gov/RxNav/APIs/RxNormAPIs.html) и [DailyMed](https://dailymed.nlm.nih.gov/dailymed/app-support-web-services.cfm). В первой части `lib/llm-adapter.mjs` содержит отдельно проверяемый адаптер для обработки уже найденных фрагментов.

> Учебный информационный сервис. Клиническое решение принимает специалист.

## Практическое задание 2

| Провайдер | Транспорт | Инструменты |
|---|---|---|
| `clinical-calculators` | JSON-RPC 2.0 через stdin/stdout | ИМТ, CKD-EPI 2021, Cockcroft–Gault, CHA₂DS₂-VASc, GCS, каталог |
| `clinical-calculators` | Streamable HTTP `:8000/mcp`; совместимый SSE `/sse` + `/messages` | те же 6 инструментов с общей валидацией |
| [`pubmed-mcp-server`](https://glama.ai/mcp/servers/cyanheads/pubmed-mcp-server) | удалённый Streamable HTTP `https://pubmed.caseyjhand.com/mcp` | поиск PubMed, получение статей, цитаты и MeSH |

```mermaid
flowchart LR
    UI[Streamlit] --> C[Асинхронный MCP-клиент]
    C --> S[stdio]
    C --> H[Streamable HTTP / SSE]
    C --> P[PubMed MCP из Glama]
    UI --> I[JSON-RPC инспектор]
```

Web-интерфейс получает список инструментов через `tools/list`, строит поля по `inputSchema` и выполняет выбранный инструмент через `tools/call`. Прямых вызовов функций из интерфейса нет.

## Запуск MCP-лаборатории

Для MCP-лаборатории требуется Python 3.11+.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m clinical_mcp.launcher
```

Откройте <http://localhost:8501>. Команда поднимает сетевой MCP на `:8000` и завершает его вместе с интерфейсом. Чтобы запустить лабораторию параллельно с чатом, задайте `$env:STREAMLIT_SERVER_PORT = "8502"` перед запуском лаборатории и откройте <http://localhost:8502>. PubMed MCP выбран по [карточке Glama](https://glama.ai/mcp/servers/cyanheads/pubmed-mcp-server), вызывается по указанному там публичному HTTPS-адресу и не требует локального процесса или API-ключа.

Локальные серверы слушают loopback-интерфейс `127.0.0.1` и недоступны другим устройствам сети. Адрес удалённого сервера можно заменить переменной `MCP_REMOTE_URL`.

Отдельные режимы:

```powershell
# stdio — процесс запускает MCP-клиент
.venv\Scripts\python -m clinical_mcp.server

# Streamable HTTP
.venv\Scripts\python -m clinical_mcp.network_server

# SSE для совместимости
.venv\Scripts\python -m clinical_mcp.network_server --transport sse
```

Для отдельного SSE-сервера укажите `http://127.0.0.1:8000/sse` в поле MCP URL сетевого источника.

Конфигурация для Cursor находится в [`.cursor/mcp.json`](.cursor/mcp.json).

## Демонстрация

1. `Локальный · stdio` → `calculate_bmi` → масса `70`, рост `175` → `22.9 кг/м²`.
2. `Сетевой · Streamable HTTP` → `calculate_gcs` → `4`, `5`, `6` → `15 баллов`.
3. `Внешний · PubMed MCP из Glama` → `pubmed_search_articles` → запрос `metformin chronic kidney disease`, `maxResults=5`, `summaryCount=3` → PMID, краткие сведения и ссылка PubMed.
4. Откройте `JSON-RPC инспектор`: слева показаны метод и аргументы, справа — результат, полученный SDK.

## Основное web-приложение

Для запуска требуется Node.js 22+. Приложение принимает до шести препаратов и учитывает возраст, СКФ, аллергии, диагнозы, беременность и лактацию. Результат состоит из проверяемых правил и фрагментов инструкций DailyMed.

```bash
git clone https://github.com/bonbon612/ai-clinical-pharmacologist.git
cd ai-clinical-pharmacologist
npm start
```

Откройте <http://127.0.0.1:4173/>.

| Маршрут | Назначение |
|---|---|
| `GET /api/review?meds=...` | полный разбор списка препаратов |
| `GET /api/search?q=...` | поиск RxNorm |
| `GET /api/passport?id=...` | RxNorm и инструкции DailyMed |
| `GET /api/label?setid=...&id=...` | проверенная инструкция SPL |
| `POST /api/mcp` | локальный JSON-RPC провайдер |

## Проверка

```powershell
npm run check
.venv\Scripts\python -m unittest discover -s tests -p "test_*.py"
```

Проверки охватывают расчёты, граничные значения, схемы инструментов, вызов через MCP-протокол и существующий анализ лекарств.

## Структура

```text
lib/, public/       первая работа: агенты RxNorm/DailyMed и веб-интерфейс
local-server.mjs   запуск первой работы
server.mjs         её HTTP API и локальный MCP
clinical_mcp/      вторая работа: калькуляторы, серверы и MCP-клиент
streamlit_app.py   интерфейс второй работы и инспектор JSON-RPC
practice3/         итоговый чат, корпус, индекс, Harness и скиллы
tests/             проверки на Node.js и Python
docs/              материалы первой и второй работ
```

## Материалы

- [Отчёт по практическому заданию 2](docs/practical_assignment_2.md)
- [Доклад PDF](docs/AI_clinical_pharmacologist_report.pdf)
- [Доклад DOCX](docs/AI_clinical_pharmacologist_report.docx)
- [Презентация к практической работе № 2](docs/Practical_2_MCP_clinical_pharmacologist.pptx)
- [Презентация основного проекта](docs/AI_clinical_pharmacologist_presentation.pptx)

## Ограничения

- RxNorm и DailyMed описывают рынок и инструкции США.
- Российские торговые названия могут отсутствовать.
- Результат калькулятора требует клинической интерпретации.
- Отсутствие найденного предупреждения не подтверждает безопасность комбинации.
- Не вводите персональные данные пациента.

## Технические источники

- [MCP Python SDK 2.x](https://py.sdk.modelcontextprotocol.io/)
- [MCP: запуск серверов](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/run/index.md)
- [MCP: клиентские транспорты](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/client/transports.md)
- [PubMed MCP в каталоге Glama](https://glama.ai/mcp/servers/cyanheads/pubmed-mcp-server)
- [Исходный код и манифест опубликованного адреса](https://github.com/cyanheads/pubmed-mcp-server/blob/main/server.json)
- [RxNorm API](https://lhncbc.nlm.nih.gov/RxNav/APIs/RxNormAPIs.html)
- [DailyMed Web Services](https://dailymed.nlm.nih.gov/dailymed/app-support-web-services.cfm)
- [Лекции по мультиагентным системам](https://edwfa.github.io/mas-lecture/)
