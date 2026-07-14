# Pharmacy Chain BI

Аналитика розницы аптечной сети (апрель 2023): данные с SFTP → PostgreSQL (звёздная
схема) → Metabase (7 дашбордов, навигация по ролям на главной). Собрано полностью
локально, без Docker (portable JRE + Metabase jar).

Гипотезы, метрики и разбор находок — в [`docs/hypotheses_and_metrics.md`](docs/hypotheses_and_metrics.md)
и в опубликованной справке: https://claude.ai/code/artifact/37f611e3-120e-4cf6-a01d-de6e1c56b014

## Ход работы

Сначала нужно было просто забрать данные с SFTP. Штатного sftp-клиента с паролем без
интерактивного ввода под рукой не нашлось, поставил Python + paramiko и написал
скрипт на скачивание. Файлов оказалось 14, суммарно около 3,3 ГБ, а самый тяжёлый —
ежедневные остатки — почти 3 ГБ. На нём соединение один раз оборвалось на 86%,
пришлось переписать загрузчик с докачкой и автопереподключением, чтобы не тянуть
всё заново.

Дальше пришло ТЗ: гипотезы по дашбордам для генерального и операционного директора,
подготовка данных и сами дашборды в Metabase, которые отвечают на 4 конкретных
вопроса — закрывать аптеку или нет, увольнять сотрудника или нет, куда везти товар,
и почему в чеке столько позиций и как сделать больше.

Первым делом сел разбираться в самих файлах — открывал каждый, смотрел колонки,
форматы дат, десятичные запятые вместо точек. В файле остатков попадались
экранированные кавычки внутри названий товаров, из-за которых наивный парсинг по
`;` расползался — пришлось переходить на нормальный csv-parser вместо `split`.

Проверил окружение: Docker и Java не было, зато уже стоял PostgreSQL 18. Решил не
тратить время на установку Docker Desktop, а поднять Metabase на portable JRE —
скачал зип с JRE и jar Metabase напрямую, без установки.

Спроектировал звёздную схему: 4 факт-таблицы (продажи, приход, ежедневные остатки,
платежи Kaspi) и 5 справочников. Место на диске поначалу было впритык (~7 ГБ
свободно), поэтому текстовые названия аптек/товаров вынес в справочники, а не
дублировал их в каждой строке факта — это сильно сэкономило место, особенно на
таблице остатков в 12,7 млн строк.

Написал ETL на Python, который стримит csv/xlsx прямо в Postgres через `COPY`, не
загружая файл целиком в память (иначе с файлом на 2,96 ГБ было бы плохо). Один запуск
упал: оказалось, в паре сотен строк продаж нет ни товара, ни цены — пустые
чек-строки, отфильтровал их отдельно и залогировал сколько отсеялось.

Поднял Metabase, настроил через API (админ-аккаунт, подключение к базе) и написал
скрипт, который через REST API сам создаёт SQL-карточки и собирает их в дашборды —
руками через интерфейс это заняло бы намного дольше.

Собрал первые 5 дашбордов и не поверил на слово, что раз карточки сохранились —
значит, всё работает: прогнал каждую и проверил, что запрос реально выполняется.
Нашёл две проблемы: Postgres ругался на `round()` от вещественных чисел (добавил
касты в `numeric`), а часть карточек про остатки возвращала пустоту — оказалось,
последний день месяца (30.04) в выгрузке полностью пустой по остаткам, будто выгрузка
оборвалась в момент архивации. Переключил все запросы на «последний день, где реально
есть данные».

Заодно наткнулся на вещь, которую нельзя было не вынести в дашборд: примерно у
половины товарных остатков на конец месяца — отрицательное количество. Это не баг
ETL, а реальный разрыв в учёте (продано или списано больше, чем оприходовано), и я
явно вывел это отдельной метрикой, чтобы не делать вид, что с данными всё идеально.

Написал документ с гипотезами и метриками под каждый из 4 вопросов ТЗ — отдельно
зафиксировал, чего в данных нет (аренда, ФОТ, HR, покупатели), чтобы дашборды не
выглядели как готовое решение «уволить/закрыть» без участия человека.

Потом попросили сделать так, чтобы на главной странице Metabase сразу было понятно,
куда идти генеральному директору, а куда операционному. Сделал две коллекции под
роли и отдельный дашборд-навигатор с текстовыми карточками-ссылками и описанием
каждого раздела, поставил его домашней страницей вместо дефолтной.

В конце ещё раз прошёлся по тому, чего не хватает, и добавил два дашборда: про
поставщиков и закупки (данные о приходе вообще не использовались до этого) и про
ассортимент — ABC-анализ товаров. На реальных данных сразу вылезла находка: 18%
товарных позиций делают 80% всей выручки сети.

## Архитектура

```
SFTP (см. credentials.local.md)   PostgreSQL 18                  Metabase
  data/*.csv, *.xlsx     --ETL-->   db: pharmacy_bi     --API-->   localhost:3000
  (продажи, приход,      etl/       schema: bi                    7 дашбордов + навигатор,
   остатки, Kaspi,       load.py    4 факта + 5 измерений          43 SQL-карточки,
   справочники)                                                    3 коллекции по ролям
```

- **etl/schema.sql** — DDL звёздной схемы.
- **etl/load.py** — потоковый загрузчик csv/xlsx → Postgres (обрабатывает 12,7 млн
  строк остатков без загрузки файла в память целиком, через `COPY`).
- **metabase/build_dashboards.py** — создаёт БД-коннектор, карточки и дашборды в
  Metabase через REST API.

## Требования

- Windows, PowerShell.
- Python 3.10+ (использовался `py -3`, ветка 3.14).
- PostgreSQL 18 (уже установлен в `C:\Program Files\PostgreSQL\18`).
- Интернет — один раз, чтобы скачать portable JRE и `metabase.jar` (~650 МБ суммарно).
- Свободное место на диске: **от 6 ГБ** (данные ~3,3 ГБ + БД ~2,1 ГБ + JRE/Metabase
  ~650 МБ).

Docker и системный Java не нужны — Metabase запускается на скачанном portable JRE.

---

## Быстрый старт (если всё уже развёрнуто на этой машине)

Данные, база и Metabase уже настроены в этом каталоге. После перезагрузки компьютера
нужно заново поднять два процесса (они не регистрируются как Windows-службы):

```powershell
# 1. PostgreSQL
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D "C:\Program Files\PostgreSQL\18\data" `
    -l "C:\Program Files\PostgreSQL\18\data\log\startup.log" start

# 2. Metabase (из корня проекта)
cd metabase
.\jdk-21.0.11+10-jre\bin\java.exe -jar metabase.jar
```

Metabase поднимается ~30 секунд. Дальше открыть **http://localhost:3000**:

| | |
|---|---|
| Логин | см. `credentials.local.md` (не в git) |
| Пароль | см. `credentials.local.md` (не в git) |

Данные и все 7 дашбордов уже внутри — главная страница сама показывает навигатор с
разделами «Генеральный директор» и «Операционный директор».

Проверить, что Postgres поднялся и в нём есть данные:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 -d pharmacy_bi `
    -c "SELECT count(*) FROM bi.fact_sales;"
```

---

## Полная пересборка с нуля (новая машина / чистый датасет)

### Шаг 1. Скачать данные с SFTP

Формат реквизитов — [`sftp.json.example`](sftp.json.example), реальные значения —
в `credentials.local.md` (не в git). Использовался Python + `paramiko`, т.к. Windows
не имеет sftp-клиента с поддержкой пароля без интерактива из коробки:

```powershell
pip install paramiko
```

```python
import paramiko
t = paramiko.Transport(('<sftp-host>', 2222))
t.connect(username='<sftp-username>', password='<sftp-password>')
sftp = paramiko.SFTPClient.from_transport(t)
for f in sftp.listdir('/data'):
    sftp.get(f'/data/{f}', f'data/{f}')
```

Ожидается 14 файлов в `data/` (~3,3 ГБ): продажи, приход, ежедневные остатки (самый
большой — 2,96 ГБ), 5 выгрузок Kaspi по юрлицам, 5 справочников.

### Шаг 2. Поднять PostgreSQL и создать базу

```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D "C:\Program Files\PostgreSQL\18\data" start

& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 `
    -c "CREATE DATABASE pharmacy_bi ENCODING 'UTF8';"
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 `
    -c "ALTER USER postgres PASSWORD '<your-postgres-password>';"

& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 -d pharmacy_bi `
    -f etl\schema.sql
```

> Локальные TCP-подключения на `127.0.0.1` в `pg_hba.conf` на этой машине настроены
> как `trust` (без пароля) — если разворачиваете на другой машине, добавьте туда
> строку `host all all 127.0.0.1/32 trust` (только для локальной разработки, не для
> продакшена) либо используйте `md5`/`scram-sha-256` и передавайте пароль везде, где
> сейчас пустая строка.

### Шаг 3. Установить зависимости и прогнать ETL

`etl/load.py` берёт параметры подключения из переменных окружения (см.
`credentials.local.md`), с дефолтами на `127.0.0.1:5432/pharmacy_bi/postgres`:

```powershell
pip install psycopg2-binary openpyxl

$env:PGBI_PASSWORD = "<your-postgres-password>"
python etl\load.py
```

Занимает ~10–15 минут, основное время — `COPY` 12,7 млн строк остатков. Скрипт
идемпотентен по структуре, но **не** по данным — при повторном запуске сначала
почистите таблицы:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h 127.0.0.1 -d pharmacy_bi -c `
    "TRUNCATE TABLE bi.fact_sales, bi.fact_receipt, bi.fact_daily_stock, bi.fact_kaspi_payment, bi.dim_pharmacy, bi.dim_product, bi.dim_employee, bi.dim_supplier, bi.dim_legal_entity RESTART IDENTITY CASCADE;"
```

Ожидаемые количества строк по завершении — см. таблицу в разделе «Модель данных»
ниже.

### Шаг 4. Скачать и запустить Metabase

```powershell
mkdir metabase
cd metabase

# portable JRE 21 (Temurin, ~47 МБ)
Invoke-WebRequest -Uri "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse" -OutFile jre.zip
Expand-Archive jre.zip -DestinationPath .
Remove-Item jre.zip

# Metabase (~600 МБ)
Invoke-WebRequest -Uri "https://downloads.metabase.com/latest/metabase.jar" -OutFile metabase.jar

.\jdk-21.0.11+10-jre\bin\java.exe -jar metabase.jar
```

Дождаться в логе `Metabase Initialization COMPLETE`, затем в новом окне:

```powershell
curl.exe -s http://localhost:3000/api/health   # должно вернуть {"status":"ok"}
```

### Шаг 5. Первичная настройка Metabase (аккаунт + подключение к БД)

Через API (то же самое можно сделать через мастер настройки в браузере):

```python
import json, urllib.request

# 1) получить setup-token
props = json.load(urllib.request.urlopen('http://localhost:3000/api/session/properties'))
token = props['setup-token']

# 2) создать администратора
req = urllib.request.Request('http://localhost:3000/api/setup',
    data=json.dumps({
        'token': token,
        'user': {'first_name': 'Admin', 'last_name': 'Pharmacy',
                  'email': 'YOUR_EMAIL', 'password': 'YOUR_PASSWORD',
                  'site_name': 'Pharmacy Chain BI'},
        'prefs': {'site_name': 'Pharmacy Chain BI', 'site_locale': 'ru', 'allow_tracking': False}
    }).encode(), headers={'Content-Type': 'application/json'}, method='POST')
session_id = json.load(urllib.request.urlopen(req))['id']
open('metabase/session.txt', 'w').write(session_id)

# 3) подключить Postgres
req = urllib.request.Request('http://localhost:3000/api/database',
    data=json.dumps({
        'engine': 'postgres', 'name': 'Pharmacy Chain BI',
        'details': {'host': '127.0.0.1', 'port': 5432, 'dbname': 'pharmacy_bi',
                     'user': 'postgres', 'password': '<your-postgres-password>',
                     'schema-filters-type': 'inclusion', 'schema-filters-patterns': 'bi',
                     'ssl': False},
        'auto_run_queries': True, 'is_full_sync': True
    }).encode(), headers={'Content-Type': 'application/json', 'X-Metabase-Session': session_id},
    method='POST')
db = json.load(urllib.request.urlopen(req))
print('database id =', db['id'])   # используется как DB_ID в build_dashboards.py
```

Если `database id` окажется не `2` — поправить константу `DB_ID` в
`metabase/build_dashboards.py`.

### Шаг 6. Собрать дашборды

```powershell
cd metabase
python build_dashboards.py
```

Функция `main()` в этом файле собирает первые 5 дашбордов (29 карточек), ещё две —
«Поставщики и закупки» и «Ассортимент и категории» (14 карточек) — собираются
отдельными функциями `build_dashboard_suppliers()` / `build_dashboard_assortment()`,
которые вызываются точечно (см. низ файла или запускайте как отдельные вызовы из
Python-консоли). ID сохраняются в `metabase/dashboard_ids.json`. Скрипт
**не идемпотентен** — повторный запуск создаст дубликаты; при пересборке сначала
удалите старые дашборды/карточки через API или UI.

Навигатор на главной странице и коллекции по ролям собираются отдельно — руками через
API (см. `metabase/collection_ids.json`, `metabase/home_dashboard_id.txt`); отдельного
скрипта под это пока нет, только точечные вызовы, которыми это было сделано.

Проверить, что все карточки реально выполняются (а не просто сохранились):

```python
import json, urllib.request
session = open('metabase/session.txt').read().strip()
ids = json.load(open('metabase/dashboard_ids.json')).values()
for did in ids:
    req = urllib.request.Request(f'http://localhost:3000/api/dashboard/{did}',
        headers={'X-Metabase-Session': session})
    dash = json.load(urllib.request.urlopen(req))
    for dc in dash['dashcards']:
        cid = dc['card_id']
        req2 = urllib.request.Request(f'http://localhost:3000/api/card/{cid}/query',
            data=b'{}', headers={'Content-Type': 'application/json', 'X-Metabase-Session': session},
            method='POST')
        res = json.load(urllib.request.urlopen(req2))
        print(did, cid, res['status'])
```

---

## Модель данных

Схема `bi` в базе `pharmacy_bi`. 4 факта на разной грануляности + 5 измерений.

| Таблица | Грануляция | Ожидаемых строк |
|---|---|---:|
| `fact_sales` | строка SKU в чеке ККМ | 826 465 |
| `fact_receipt` | строка SKU в приходной накладной | 136 276 |
| `fact_daily_stock` | день × аптека × товар | 12 699 750 |
| `fact_kaspi_payment` | операция эквайринга Kaspi | 256 476 |
| `dim_pharmacy` | справочник аптек | 589 |
| `dim_product` | справочник товаров | 28 188 |
| `dim_supplier` | поставщики | 121 |
| `dim_employee` | кассиры | 36 |
| `dim_legal_entity` | юрлица | 5 |

Полный DDL — [`etl/schema.sql`](etl/schema.sql).

## Дашборды

| # | Название | Аудитория | Вопрос |
|---|---|---|---|
| 1 | Обзор сети | ГД | стратегический срез по сети |
| 2 | Эффективность аптек | ГД + ОД | закрыть аптеку или оставить |
| 3 | Эффективность персонала | ОД | уволить сотрудника или оставить |
| 4 | Товарные остатки и перемещения | ОД | товар увезти или привезти |
| 5 | Анализ чека | ОД | позиций в чеке и как увеличить |
| 6 | Поставщики и закупки | ГД + ОД | наценка и качество поставки по поставщику |
| 7 | Ассортимент и категории | ГД | ABC-анализ: какие SKU делают выручку и маржу |

Разбор метрик и формул по каждому вопросу — [`docs/hypotheses_and_metrics.md`](docs/hypotheses_and_metrics.md).

### Навигация на главной

Дашборды разложены по трём коллекциям Metabase — «Генеральный директор», «Операционный
директор» и «Общие дашборды» (для 2 и 6, актуальных обеим ролям). Домашней страницей
(`custom-homepage-dashboard`) вместо дефолтной стоит отдельный дашборд-навигатор —
текстовые карточки-ссылки, сгруппированные по роли, с описанием, что смотреть в каждом
разделе. ID коллекций — `metabase/collection_ids.json`, ID навигатора —
`metabase/home_dashboard_id.txt`.

## Важные особенности данных (учтено в SQL-запросах дашбордов)

- **30.04.2023 в остатках — «пустой» день выгрузки**: во всех строках `Остаток на
  конец дня = 0`, хотя на начало дня встречаются ненулевые значения. Все запросы
  «на последнюю дату» в дашбордах явно ищут последний день с `qty_end <> 0`
  (фактически 29.04), а не `max(stock_date)`.
- **~51% строк остатков на конец периода — с отрицательным количеством** — признак
  разрыва учёта (продано/списано больше, чем оприходовано), а не ошибка ETL.
  Вынесено отдельной метрикой в дашборд 4.
- В Postgres колонки количества в `fact_daily_stock` — `REAL` (float4), а не
  `NUMERIC`: `round(x, 2)` в Postgres не существует для `double precision` —
  везде, где считаются проценты по ним, стоит явный `::numeric`-каст.

## Структура проекта

```
testovoe/
├── data/                          # 14 файлов с SFTP (~3,3 ГБ, не в git)
├── etl/
│   ├── schema.sql                 # DDL звёздной схемы
│   ├── load.py                    # ETL: csv/xlsx → Postgres
│   └── load_log.txt               # лог последнего запуска
├── docs/
│   └── hypotheses_and_metrics.md  # гипотезы по дашбордам и метрики
├── metabase/
│   ├── build_dashboards.py        # сборка карточек/дашбордов через API
│   ├── dashboard_ids.json         # ID всех 7 дашбордов
│   ├── collection_ids.json        # ID коллекций ГД / ОД / Общие
│   ├── home_dashboard_id.txt      # ID дашборда-навигатора (домашняя страница)
│   ├── session.txt                # текущий Metabase session id, не в git
│   ├── metabase.jar                # ~600 МБ, не в git
│   └── jdk-21.0.11+10-jre/        # portable JRE, не в git
├── sftp.json                      # реальные реквизиты SFTP, не в git
├── sftp.json.example              # шаблон формата (в git)
├── credentials.local.md           # реальные пароли для локальной разработки, не в git
└── README.md
```

## Публикация в GitLab

Репозиторий уже инициализирован (`git init`) и в нём один коммит — только исходники
(~130 КБ): `.gitignore` отсекает данные с SFTP, `metabase.jar`, portable JRE, локальную
БД Metabase и все файлы с реальными паролями (`credentials.local.md`, `sftp.json`).

Дальше — создать пустой проект на GitLab (без README/license от самого GitLab, чтобы
не ловить конфликт при первом push) и подключить его как remote:

```powershell
git remote add origin https://gitlab.com/<namespace>/<project>.git
git branch -M main
git push -u origin main
```

Перед пушем стоит ещё раз проверить, что секреты не проскочили:

```powershell
git log --all -p | Select-String "PharmBI2023secure|F3LmOBb1mMVknXOJn5yQ|rabochiiakkaunt18"
```

Если эта команда ничего не находит — можно пушить. Если репозиторий на GitLab
публичный, самим GitLab-проектом стоит поделиться, а `credentials.local.md` передать
тем, кому нужно, отдельно (почта/чат/менеджер паролей) — он специально не в git.

## Учётные данные (только локальная разработка)

| Сервис | Хост | Пользователь | Пароль |
|---|---|---|---|
| PostgreSQL | `127.0.0.1:5432`, база `pharmacy_bi` | `postgres` | см. `credentials.local.md` |
| Metabase | http://localhost:3000 | см. `credentials.local.md` | см. `credentials.local.md` |
| SFTP (источник) | см. `credentials.local.md` | см. `credentials.local.md` | см. `credentials.local.md` |

`credentials.local.md` — локальный файл с реальными значениями, не входит в git
(см. `.gitignore`). Шаблон структуры SFTP-конфига — [`sftp.json.example`](sftp.json.example).

Все три — учётки для локальной песочницы на одной машине, не предназначены для
продакшена или совместного доступа.

## Типичные проблемы

- **`round(double precision, integer) does not exist`** при выполнении карточки в
  Metabase — где-то в SQL остался `REAL`/`double precision` без каста в `::numeric`
  перед `round(x, N)` с двумя аргументами. Ищите в `build_dashboards.py` деления
  величин из `fact_daily_stock`.
- **Пустая выдача в карточках про остатки** — проверьте, что запрос не использует
  `max(stock_date)` напрямую (см. раздел про 30.04 выше).
- **Кириллица превращается в `????` в консоли** — команды Python в этом проекте
  оборачивают `sys.stdout`/`sys.stderr` в `io.TextIOWrapper(..., encoding='utf-8')`;
  без этого PowerShell/cp1251-консоль ломает вывод (не сами данные — они всегда
  хранятся в БД как UTF-8).
- **Не хватает места на диске** — `fact_daily_stock` при первой загрузке временно
  раздувает `pg_wal` до ~1 ГБ поверх ~1,4 ГБ самой таблицы; держите минимум 3 ГБ
  свободными до начала ETL, они освобождаются после `COMMIT` и чекпоинта.
