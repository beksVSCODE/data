import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', line_buffering=True)
import json
import urllib.request
import os

BASE = os.path.dirname(__file__)
SESSION = open(os.path.join(BASE, 'session.txt')).read().strip()
DB_ID = 2
API = 'http://localhost:3000/api'


def call(method, path, payload=None):
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(API + path, data=data,
                                  headers={'Content-Type': 'application/json', 'X-Metabase-Session': SESSION},
                                  method=method)
    try:
        resp = urllib.request.urlopen(req)
        raw = resp.read()
        return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        print('HTTP ERROR', method, path, e.code)
        print(e.read().decode('utf-8', 'replace')[:1000])
        raise


def create_card(name, sql, display='table', description=None, viz=None):
    payload = {
        'name': name,
        'description': description,
        'dataset_query': {
            'type': 'native',
            'native': {'query': sql},
            'database': DB_ID,
        },
        'display': display,
        'visualization_settings': viz or {},
        'collection_id': None,
    }
    card = call('POST', '/card', payload)
    print(f'  card created: [{card["id"]}] {name}')
    return card['id']


def create_dashboard(name, description):
    dash = call('POST', '/dashboard', {'name': name, 'description': description})
    print(f'dashboard created: [{dash["id"]}] {name}')
    return dash['id']


def layout_dashboard(dashboard_id, placements):
    """placements: list of (card_id, row, col, size_x, size_y)"""
    dashcards = []
    for i, (card_id, row, col, size_x, size_y) in enumerate(placements, start=1):
        dashcards.append({
            'id': -i, 'card_id': card_id, 'row': row, 'col': col,
            'size_x': size_x, 'size_y': size_y, 'series': [], 'parameter_mappings': []
        })
    call('PUT', f'/dashboard/{dashboard_id}', {'dashcards': dashcards})
    print(f'  layout applied: {len(dashcards)} cards')


# ============================================================================
# DASHBOARD 1 — Обзор сети (Генеральный директор)
# ============================================================================

def build_dashboard_network_overview():
    print('\n=== Обзор сети (ГД) ===')
    c_rev = create_card('Выручка за месяц, KZT', 'SELECT round(sum(price*qty)) AS "Выручка" FROM bi.fact_sales', 'scalar')
    c_profit = create_card('Валовая прибыль, KZT',
                            "SELECT round(sum((price-coalesce(zakup_price,price))*qty)) AS \"Валовая прибыль\" FROM bi.fact_sales", 'scalar')
    c_margin = create_card('Валовая маржа, %',
                            "SELECT round(100*sum((price-coalesce(zakup_price,price))*qty)/nullif(sum(price*qty),0),2) AS \"Маржа %\" FROM bi.fact_sales", 'scalar')
    c_avgcheck = create_card('Средний чек, KZT',
                              'SELECT round(sum(price*qty)/nullif(count(distinct doc_num),0)) AS "Средний чек" FROM bi.fact_sales', 'scalar')
    c_receipts = create_card('Количество чеков', 'SELECT count(distinct doc_num) AS "Чеков" FROM bi.fact_sales', 'scalar')
    c_items = create_card('Позиций в чеке (в среднем)',
                           'SELECT round(avg(cnt),2) AS "Позиций в чеке" FROM (SELECT doc_num, count(distinct ware_id) cnt FROM bi.fact_sales GROUP BY doc_num) t', 'scalar')

    c_rev_trend = create_card('Выручка по дням',
        'SELECT sale_date AS "Дата", round(sum(price*qty)) AS "Выручка" FROM bi.fact_sales GROUP BY 1 ORDER BY 1', 'line')

    c_city = create_card('Выручка по городам',
        "SELECT coalesce(p.city,'Не указан') AS \"Город\", round(sum(s.price*s.qty)) AS \"Выручка\" "
        "FROM bi.fact_sales s JOIN bi.dim_pharmacy p ON p.pharmacy_id=s.pharmacy_id GROUP BY 1 ORDER BY 2 DESC", 'bar')

    c_legal = create_card('Выручка по юрлицам',
        "SELECT coalesce(p.legal_entity,'Не указано') AS \"Юрлицо\", round(sum(s.price*s.qty)) AS \"Выручка\" "
        "FROM bi.fact_sales s JOIN bi.dim_pharmacy p ON p.pharmacy_id=s.pharmacy_id GROUP BY 1 ORDER BY 2 DESC", 'bar')

    c_kaspi = create_card('Комиссия эквайринга Kaspi по юрлицам',
        "SELECT k.legal_entity AS \"Юрлицо\", round(sum(k.amount)) AS \"Оборот по картам\", "
        "round(sum(coalesce(k.commission_amount,0)+coalesce(k.card_commission_amount,0))) AS \"Комиссия, KZT\", "
        "round(100*sum(coalesce(k.commission_amount,0)+coalesce(k.card_commission_amount,0))/nullif(sum(k.amount),0),2) AS \"Комиссия, %\" "
        "FROM bi.fact_kaspi_payment k WHERE k.op_type='Покупка' GROUP BY 1 ORDER BY 2 DESC", 'table')

    c_topbottom = create_card('Топ-10 и антитоп-10 аптек по выручке',
        "SELECT * FROM ("
        "  (SELECT p.name AS \"Аптека\", p.city AS \"Город\", round(sum(s.price*s.qty)) AS \"Выручка\", 'Топ' AS \"Группа\" "
        "   FROM bi.fact_sales s JOIN bi.dim_pharmacy p ON p.pharmacy_id=s.pharmacy_id GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10) "
        "  UNION ALL "
        "  (SELECT p.name AS \"Аптека\", p.city AS \"Город\", round(sum(s.price*s.qty)) AS \"Выручка\", 'Антитоп' AS \"Группа\" "
        "   FROM bi.fact_sales s JOIN bi.dim_pharmacy p ON p.pharmacy_id=s.pharmacy_id GROUP BY 1,2 ORDER BY 3 ASC LIMIT 10)"
        ") t ORDER BY \"Группа\" DESC, \"Выручка\" DESC", 'table')

    dash_id = create_dashboard('1. Обзор сети (ГД)',
        'Стратегический обзор сети для генерального директора: динамика выручки, маржи, сравнение городов, юрлиц, стоимость эквайринга, топ/антитоп аптек.')
    layout_dashboard(dash_id, [
        (c_rev, 0, 0, 4, 4), (c_profit, 0, 4, 4, 4), (c_margin, 0, 8, 4, 4),
        (c_avgcheck, 0, 12, 4, 4), (c_receipts, 0, 16, 4, 4), (c_items, 0, 20, 4, 4),
        (c_rev_trend, 4, 0, 24, 8),
        (c_city, 12, 0, 12, 8), (c_legal, 12, 12, 12, 8),
        (c_kaspi, 20, 0, 24, 8),
        (c_topbottom, 28, 0, 24, 10),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 2 — Эффективность аптек: закрыть или оставить
# ============================================================================

def build_dashboard_pharmacy_efficiency():
    print('\n=== Эффективность аптек (закрыть/оставить) ===')

    scorecard_sql = """
WITH sales_agg AS (
  SELECT pharmacy_id,
         sum(price*qty) AS revenue,
         sum((price-coalesce(zakup_price,price))*qty) AS gross_profit,
         count(distinct doc_num) AS receipts
  FROM bi.fact_sales GROUP BY pharmacy_id
),
items_per_check AS (
  SELECT pharmacy_id, avg(cnt) AS avg_items_per_check FROM (
    SELECT pharmacy_id, doc_num, count(distinct ware_id) cnt FROM bi.fact_sales GROUP BY pharmacy_id, doc_num
  ) t GROUP BY pharmacy_id
),
stock_agg AS (
  SELECT pharmacy_id,
         sum(qty_writeoff) AS writeoff_units,
         sum(qty_sold) AS sold_units_stockfile,
         sum(qty_return) AS return_units
  FROM bi.fact_daily_stock GROUP BY pharmacy_id
),
frozen AS (
  SELECT pharmacy_id, sum(qty_end*cost_price) AS frozen_capital
  FROM bi.fact_daily_stock WHERE stock_date=(SELECT max(stock_date) FROM bi.fact_daily_stock WHERE qty_end<>0)
  GROUP BY pharmacy_id
)
SELECT p.name AS "Аптека", p.city AS "Город", p.legal_entity AS "Юрлицо",
       round(sa.revenue) AS "Выручка",
       round(100*sa.gross_profit/nullif(sa.revenue,0),2) AS "Маржа %",
       sa.receipts AS "Чеков",
       round(sa.revenue/nullif(sa.receipts,0)) AS "Средний чек",
       round(ipc.avg_items_per_check::numeric,2) AS "Позиций в чеке",
       round((100*st.writeoff_units/nullif(st.sold_units_stockfile,0))::numeric,2) AS "Списания %",
       round((100*st.return_units/nullif(st.sold_units_stockfile,0))::numeric,2) AS "Возвраты %",
       round(f.frozen_capital) AS "Заморожено в остатках",
       rank() OVER (ORDER BY sa.revenue DESC) AS "Ранг по выручке"
FROM sales_agg sa
JOIN bi.dim_pharmacy p ON p.pharmacy_id=sa.pharmacy_id
LEFT JOIN items_per_check ipc ON ipc.pharmacy_id=sa.pharmacy_id
LEFT JOIN stock_agg st ON st.pharmacy_id=sa.pharmacy_id
LEFT JOIN frozen f ON f.pharmacy_id=sa.pharmacy_id
ORDER BY sa.revenue DESC
"""
    c_score = create_card('Скоринг аптек: выручка, маржа, чек, списания', scorecard_sql, 'table',
                           description='Основная таблица для решения "закрыть/оставить": сортировка по выручке, видна маржа, списания, замороженный капитал.')

    c_bottom = create_card('Антитоп-15 аптек по выручке',
        "SELECT p.name AS \"Аптека\", round(sum(s.price*s.qty)) AS \"Выручка\" "
        "FROM bi.fact_sales s JOIN bi.dim_pharmacy p ON p.pharmacy_id=s.pharmacy_id "
        "GROUP BY 1 ORDER BY 2 ASC LIMIT 15", 'bar')

    c_writeoff = create_card('Топ-15 аптек по доле списаний',
        "SELECT p.name AS \"Аптека\", round((100*sum(f.qty_writeoff)/nullif(sum(f.qty_sold),0))::numeric,2) AS \"Списания, % от продаж\" "
        "FROM bi.fact_daily_stock f JOIN bi.dim_pharmacy p ON p.pharmacy_id=f.pharmacy_id "
        "GROUP BY 1 HAVING sum(f.qty_sold) > 100 ORDER BY 2 DESC LIMIT 15", 'bar')

    c_turnover = create_card('Топ-15 аптек с низкой оборачиваемостью (капитал/выручка)',
        "SELECT p.name AS \"Аптека\", round((st.frozen_capital/nullif(sa.revenue,0))::numeric,3) AS \"Заморож.капитал / месячная выручка\" "
        "FROM (SELECT pharmacy_id, sum(price*qty) AS revenue FROM bi.fact_sales GROUP BY pharmacy_id) sa "
        "JOIN (SELECT pharmacy_id, sum(qty_end*cost_price) AS frozen_capital FROM bi.fact_daily_stock "
        "      WHERE stock_date=(SELECT max(stock_date) FROM bi.fact_daily_stock WHERE qty_end<>0) GROUP BY pharmacy_id) st ON st.pharmacy_id=sa.pharmacy_id "
        "JOIN bi.dim_pharmacy p ON p.pharmacy_id=sa.pharmacy_id "
        "ORDER BY 2 DESC LIMIT 15", 'bar')

    dash_id = create_dashboard('2. Эффективность аптек — закрыть или оставить (ГД+ОД)',
        'Скоринг каждой аптеки по выручке, марже, среднему чеку, списаниям и оборачиваемости капитала. '
        'ВАЖНО: в датасете нет аренды и ФОТ — маржа здесь валовая, не операционная прибыль. '
        'Решение о закрытии должно дополнительно учитывать эти затраты.')
    layout_dashboard(dash_id, [
        (c_score, 0, 0, 24, 12),
        (c_bottom, 12, 0, 12, 9), (c_writeoff, 12, 12, 12, 9),
        (c_turnover, 21, 0, 24, 9),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 3 — Эффективность персонала: уволить или оставить
# ============================================================================

def build_dashboard_staff_efficiency():
    print('\n=== Эффективность персонала (уволить/оставить) ===')

    scorecard_sql = """
WITH emp AS (
  SELECT owner_id,
         sum(price*qty) AS revenue,
         count(distinct doc_num) AS receipts,
         count(distinct pharmacy_id) AS pharmacies_worked,
         count(distinct sale_date) AS active_days
  FROM bi.fact_sales WHERE owner_id IS NOT NULL GROUP BY owner_id
),
items AS (
  SELECT owner_id, avg(cnt) AS avg_items_per_check FROM (
    SELECT owner_id, doc_num, count(distinct ware_id) cnt FROM bi.fact_sales WHERE owner_id IS NOT NULL GROUP BY owner_id, doc_num
  ) t GROUP BY owner_id
)
SELECT d.username AS "Сотрудник",
       round(e.revenue) AS "Выручка",
       e.receipts AS "Чеков",
       e.active_days AS "Активных дней",
       round(e.revenue/nullif(e.active_days,0)) AS "Выручка/день",
       round(e.revenue/nullif(e.receipts,0)) AS "Средний чек",
       round(i.avg_items_per_check::numeric,2) AS "Позиций в чеке",
       e.pharmacies_worked AS "Точек работы",
       rank() OVER (ORDER BY e.revenue/nullif(e.active_days,0) DESC) AS "Ранг по выручке/день"
FROM emp e
JOIN bi.dim_employee d ON d.owner_id=e.owner_id
LEFT JOIN items i ON i.owner_id=e.owner_id
ORDER BY "Выручка/день" DESC
"""
    c_score = create_card('Скоринг сотрудников: выручка/день, чек, позиции', scorecard_sql, 'table',
                           description='Основная таблица для решения "уволить/оставить": продуктивность на отработанный день, нормированная метрика.')

    c_top = create_card('Топ-10 сотрудников по выручке/день',
        "SELECT d.username AS \"Сотрудник\", round(e.revenue/nullif(e.active_days,0)) AS \"Выручка/день\" "
        "FROM (SELECT owner_id, sum(price*qty) revenue, count(distinct sale_date) active_days FROM bi.fact_sales WHERE owner_id IS NOT NULL GROUP BY owner_id) e "
        "JOIN bi.dim_employee d ON d.owner_id=e.owner_id ORDER BY 2 DESC LIMIT 10", 'bar')

    c_items_top = create_card('Топ-10 сотрудников по позициям в чеке (навык допродажи)',
        "SELECT d.username AS \"Сотрудник\", round(avg(t.cnt)::numeric,2) AS \"Позиций в чеке\" "
        "FROM (SELECT owner_id, doc_num, count(distinct ware_id) cnt FROM bi.fact_sales WHERE owner_id IS NOT NULL GROUP BY owner_id, doc_num) t "
        "JOIN bi.dim_employee d ON d.owner_id=t.owner_id "
        "GROUP BY d.username HAVING count(*) > 30 ORDER BY 2 DESC LIMIT 10", 'bar')

    c_bottom = create_card('Антитоп-10 сотрудников по выручке/день',
        "SELECT d.username AS \"Сотрудник\", round(e.revenue/nullif(e.active_days,0)) AS \"Выручка/день\" "
        "FROM (SELECT owner_id, sum(price*qty) revenue, count(distinct sale_date) active_days FROM bi.fact_sales WHERE owner_id IS NOT NULL GROUP BY owner_id) e "
        "JOIN bi.dim_employee d ON d.owner_id=e.owner_id ORDER BY 2 ASC LIMIT 10", 'bar')

    dash_id = create_dashboard('3. Эффективность персонала — уволить или оставить (ОД)',
        'Продуктивность кассиров: выручка на отработанный день, средний чек, позиций в чеке. '
        'ВАЖНО: нет HR-данных (стаж, нарушения, жалобы) — это только транзакционная продуктивность, '
        'решение об увольнении должно дополняться данными HR.')
    layout_dashboard(dash_id, [
        (c_score, 0, 0, 24, 12),
        (c_top, 12, 0, 12, 9), (c_items_top, 12, 12, 12, 9),
        (c_bottom, 21, 0, 24, 9),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 4 — Товарные остатки и перемещения: увезти или привезти
# ============================================================================

def build_dashboard_stock_transfer():
    print('\n=== Товарные остатки и перемещения (увезти/привезти) ===')

    c_frozen = create_card('Заморожено в остатках по сети, KZT',
        "SELECT round(sum(GREATEST(qty_end,0)*cost_price)) AS \"Заморожено\" FROM bi.fact_daily_stock "
        "WHERE stock_date=(SELECT max(stock_date) FROM bi.fact_daily_stock WHERE qty_end<>0)", 'scalar',
        description='Стоимость физически имеющегося на полке товара (только положительные остатки).')

    c_negative = create_card('Доля позиций с отрицательным остатком (проблема учёта)',
        "SELECT round(100.0*count(*) FILTER (WHERE qty_end<0)/count(*),2) AS \"Доля отрицательных остатков, %\" "
        "FROM bi.fact_daily_stock WHERE stock_date=(SELECT max(stock_date) FROM bi.fact_daily_stock WHERE qty_end<>0)", 'scalar',
        description='Отрицательный остаток означает расхождение учёта (продано/списано больше, чем было оприходовано) — признак недостачи или ошибок в системе, не физическая реальность.')

    c_deadstock = create_card('Топ-50 залежалых позиций (0 продаж за месяц, есть остаток)',
        """WITH last_day AS (SELECT max(stock_date) d FROM bi.fact_daily_stock WHERE qty_end<>0),
totals AS (SELECT pharmacy_id, ware_id, sum(qty_sold) AS month_sold FROM bi.fact_daily_stock GROUP BY pharmacy_id, ware_id),
last_stock AS (SELECT pharmacy_id, ware_id, qty_end, cost_price FROM bi.fact_daily_stock, last_day WHERE stock_date=last_day.d)
SELECT p.name AS "Аптека", pr.name AS "Товар", round(ls.qty_end::numeric,0) AS "Остаток, шт",
       round((ls.qty_end*ls.cost_price)::numeric,0) AS "Заморожено, KZT"
FROM last_stock ls
JOIN totals t ON t.pharmacy_id=ls.pharmacy_id AND t.ware_id=ls.ware_id
JOIN bi.dim_pharmacy p ON p.pharmacy_id=ls.pharmacy_id
JOIN bi.dim_product pr ON pr.ware_id=ls.ware_id
WHERE t.month_sold = 0 AND ls.qty_end > 0
ORDER BY "Заморожено, KZT" DESC LIMIT 50""", 'table',
        description='Товар лежит на остатке весь месяц без единой продажи — кандидат на вывоз/возврат поставщику.')

    c_stockout = create_card('Топ-50 риск стокаута (высокий спрос, остаток обнулён)',
        """WITH last_day AS (SELECT max(stock_date) d FROM bi.fact_daily_stock WHERE qty_end<>0),
speed AS (SELECT pharmacy_id, ware_id, sum(qty_sold)/30.0 AS daily_speed FROM bi.fact_daily_stock GROUP BY pharmacy_id, ware_id),
last_stock AS (SELECT pharmacy_id, ware_id, qty_end FROM bi.fact_daily_stock, last_day WHERE stock_date=last_day.d)
SELECT p.name AS "Аптека", pr.name AS "Товар", round(ls.qty_end::numeric,0) AS "Остаток, шт",
       round(sp.daily_speed::numeric,2) AS "Продаж/день"
FROM last_stock ls
JOIN speed sp ON sp.pharmacy_id=ls.pharmacy_id AND sp.ware_id=ls.ware_id
JOIN bi.dim_pharmacy p ON p.pharmacy_id=ls.pharmacy_id
JOIN bi.dim_product pr ON pr.ware_id=ls.ware_id
WHERE sp.daily_speed > 0.3 AND ls.qty_end <= 0
ORDER BY sp.daily_speed DESC LIMIT 50""", 'table',
        description='Товар активно продаётся, но остаток на конец месяца нулевой/отрицательный — упущенные продажи, нужно привезти.')

    c_transfer = create_card('Кандидаты на перемещение между аптеками (излишек / дефицит)',
        """WITH last_day AS (SELECT max(stock_date) d FROM bi.fact_daily_stock WHERE qty_end<>0),
speed AS (SELECT pharmacy_id, ware_id, sum(qty_sold)/30.0 AS daily_speed FROM bi.fact_daily_stock GROUP BY pharmacy_id, ware_id),
last_stock AS (SELECT pharmacy_id, ware_id, qty_end FROM bi.fact_daily_stock, last_day WHERE stock_date=last_day.d),
joined AS (
  SELECT ls.pharmacy_id, ls.ware_id, ls.qty_end, sp.daily_speed,
         CASE WHEN sp.daily_speed>0 THEN ls.qty_end/sp.daily_speed ELSE NULL END AS days_of_supply
  FROM last_stock ls LEFT JOIN speed sp ON sp.pharmacy_id=ls.pharmacy_id AND sp.ware_id=ls.ware_id
),
excess AS (SELECT * FROM joined WHERE days_of_supply > 45),
deficit AS (SELECT * FROM joined WHERE qty_end <= 0 AND daily_speed > 0.3)
SELECT pr.name AS "Товар",
       ppe.name AS "Излишек в аптеке", round(pe.qty_end::numeric,0) AS "Остаток (излишек)", round(pe.days_of_supply::numeric,0) AS "Дней запаса",
       ppd.name AS "Дефицит в аптеке", round(pd.daily_speed::numeric,2) AS "Продаж/день (дефицит)"
FROM excess pe
JOIN deficit pd ON pd.ware_id = pe.ware_id AND pd.pharmacy_id <> pe.pharmacy_id
JOIN bi.dim_product pr ON pr.ware_id = pe.ware_id
JOIN bi.dim_pharmacy ppe ON ppe.pharmacy_id = pe.pharmacy_id
JOIN bi.dim_pharmacy ppd ON ppd.pharmacy_id = pd.pharmacy_id
ORDER BY pe.days_of_supply DESC LIMIT 50""", 'table',
        description='Один и тот же товар: избыток в одной аптеке (>45 дней запаса) и дефицит в другой (остаток обнулён при спросе) — перемещение вместо новой закупки.')

    c_writeoff_supplier = create_card('Топ-15 поставщиков по объёму списаний',
        "SELECT s.name AS \"Поставщик\", round(sum(f.qty_writeoff)::numeric,0) AS \"Списано, шт\" "
        "FROM bi.fact_daily_stock f JOIN bi.dim_supplier s ON s.supplier_id=f.supplier_id "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 15", 'bar')

    dash_id = create_dashboard('4. Товарные остатки и перемещения — увезти или привезти (ОД)',
        'Залежалый товар, риск стокаута, кандидаты на перемещение между аптеками вместо новой закупки, списания по поставщикам.')
    layout_dashboard(dash_id, [
        (c_frozen, 0, 0, 6, 4), (c_negative, 0, 6, 6, 4),
        (c_writeoff_supplier, 0, 12, 12, 8),
        (c_deadstock, 8, 0, 12, 11), (c_stockout, 8, 12, 12, 11),
        (c_transfer, 19, 0, 24, 12),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 5 — Анализ чека: позиции и как увеличить
# ============================================================================

def build_dashboard_basket_analysis():
    print('\n=== Анализ чека (позиции в чеке) ===')

    c_hist = create_card('Распределение чеков по числу позиций',
        "SELECT cnt AS \"Позиций в чеке\", count(*) AS \"Число чеков\" "
        "FROM (SELECT doc_num, count(distinct ware_id) cnt FROM bi.fact_sales GROUP BY doc_num) t "
        "GROUP BY cnt ORDER BY cnt LIMIT 20", 'bar')

    c_trend = create_card('Среднее число позиций в чеке по дням',
        "SELECT sale_date AS \"Дата\", round(avg(cnt)::numeric,2) AS \"Позиций в чеке\" "
        "FROM (SELECT sale_date, doc_num, count(distinct ware_id) cnt FROM bi.fact_sales GROUP BY sale_date, doc_num) t "
        "GROUP BY sale_date ORDER BY sale_date", 'line')

    c_hour = create_card('Позиций в чеке по часам дня',
        "SELECT extract(hour from t.ts)::int AS \"Час\", round(avg(t.cnt)::numeric,2) AS \"Позиций в чеке\", count(*) AS \"Чеков\" "
        "FROM (SELECT doc_num, min(sale_ts) ts, count(distinct ware_id) cnt FROM bi.fact_sales GROUP BY doc_num) t "
        "GROUP BY 1 ORDER BY 1", 'bar')

    c_value_corr = create_card('Средний чек в зависимости от числа позиций',
        "SELECT cnt AS \"Позиций в чеке\", round(avg(total)::numeric,0) AS \"Средний чек, KZT\" "
        "FROM (SELECT doc_num, count(distinct ware_id) cnt, sum(price*qty) total FROM bi.fact_sales GROUP BY doc_num) t "
        "GROUP BY cnt HAVING count(*) > 20 ORDER BY cnt LIMIT 20", 'bar',
        description='Подтверждает связь: больше позиций в чеке -> выше сумма чека.')

    c_basket = create_card('Топ-20 пар товаров, которые чаще всего покупают вместе',
        """WITH lines AS (SELECT doc_num, ware_id FROM bi.fact_sales GROUP BY doc_num, ware_id),
pairs AS (
  SELECT a.ware_id AS ware_a, b.ware_id AS ware_b, count(*) AS pair_count
  FROM lines a JOIN lines b ON a.doc_num=b.doc_num AND a.ware_id < b.ware_id
  GROUP BY 1,2 HAVING count(*) >= 5
)
SELECT pa.name AS "Товар A", pb.name AS "Товар B", p.pair_count AS "Совместных чеков"
FROM pairs p
JOIN bi.dim_product pa ON pa.ware_id=p.ware_a
JOIN bi.dim_product pb ON pb.ware_id=p.ware_b
ORDER BY p.pair_count DESC LIMIT 20""", 'table',
        description='Основа для кросс-мерчандайзинга и подсказок на кассе "с этим товаром часто покупают".')

    dash_id = create_dashboard('5. Анализ чека — позиции и рост среднего чека (ОД)',
        'Сколько позиций в чеке, от чего зависит (время суток, день), и что покупают вместе для роста среднего чека.')
    layout_dashboard(dash_id, [
        (c_hist, 0, 0, 12, 8), (c_trend, 0, 12, 12, 8),
        (c_hour, 8, 0, 12, 8), (c_value_corr, 8, 12, 12, 8),
        (c_basket, 16, 0, 24, 10),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 6 — Поставщики и закупки
# ============================================================================

def build_dashboard_suppliers():
    print('\n=== Поставщики и закупки (ГД+ОД) ===')

    c_kpi_volume = create_card('Объём закупок за месяц, KZT',
        "SELECT round(sum(zakup_price*qty)) AS \"Закуплено\" FROM bi.fact_receipt", 'scalar')

    c_kpi_markup = create_card('Средняя наценка поставщиков, %',
        "SELECT round((100*sum((price-zakup_price)*qty)/nullif(sum(zakup_price*qty),0))::numeric,2) AS \"Наценка %\" "
        "FROM bi.fact_receipt WHERE zakup_price > 0", 'scalar')

    scorecard_sql = """
WITH receipts AS (
  SELECT supplier_id,
         sum(zakup_price*qty) AS purchase_volume,
         sum((price-zakup_price)*qty) AS markup_value,
         count(distinct doc_num) AS invoices,
         count(distinct ware_id) AS distinct_skus
  FROM bi.fact_receipt WHERE supplier_id IS NOT NULL GROUP BY supplier_id
),
stock_by_supplier AS (
  SELECT supplier_id, sum(qty_in) AS received_units, sum(qty_writeoff) AS writeoff_units
  FROM bi.fact_daily_stock WHERE supplier_id IS NOT NULL GROUP BY supplier_id
)
SELECT s.name AS "Поставщик",
       round(r.purchase_volume) AS "Объём закупок",
       r.invoices AS "Накладных",
       r.distinct_skus AS "SKU",
       round((100*r.markup_value/nullif(r.purchase_volume,0))::numeric,2) AS "Наценка %",
       round((100*sb.writeoff_units/nullif(sb.received_units,0))::numeric,2) AS "Списания, % от прихода",
       rank() OVER (ORDER BY r.purchase_volume DESC) AS "Ранг по объёму"
FROM receipts r
JOIN bi.dim_supplier s ON s.supplier_id=r.supplier_id
LEFT JOIN stock_by_supplier sb ON sb.supplier_id=r.supplier_id
ORDER BY r.purchase_volume DESC
"""
    c_score = create_card('Скоринг поставщиков: объём, наценка, списания', scorecard_sql, 'table',
        description='Объём закупок, средняя наценка (потенциал маржи) и доля списаний (риск качества поставки) по каждому поставщику.')

    c_top_volume = create_card('Топ-15 поставщиков по объёму закупок',
        "SELECT s.name AS \"Поставщик\", round(sum(f.zakup_price*f.qty)) AS \"Объём закупок\" "
        "FROM bi.fact_receipt f JOIN bi.dim_supplier s ON s.supplier_id=f.supplier_id "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 15", 'bar')

    c_top_markup = create_card('Топ-15 поставщиков по наценке',
        "SELECT s.name AS \"Поставщик\", round((100*sum((f.price-f.zakup_price)*f.qty)/nullif(sum(f.zakup_price*f.qty),0))::numeric,2) AS \"Наценка %\" "
        "FROM bi.fact_receipt f JOIN bi.dim_supplier s ON s.supplier_id=f.supplier_id "
        "WHERE f.zakup_price>0 GROUP BY 1 HAVING sum(f.zakup_price*f.qty) > 100000 ORDER BY 2 DESC LIMIT 15", 'bar',
        description='Только поставщики с объёмом закупок от 100 000 KZT, чтобы исключить случайные единичные поставки.')

    c_top_writeoff = create_card('Топ-15 поставщиков по доле списаний (риск качества)',
        "SELECT s.name AS \"Поставщик\", round((100*sum(f.qty_writeoff)/nullif(sum(f.qty_in),0))::numeric,2) AS \"Списания, % от прихода\" "
        "FROM bi.fact_daily_stock f JOIN bi.dim_supplier s ON s.supplier_id=f.supplier_id "
        "GROUP BY 1 HAVING sum(f.qty_in) > 50 ORDER BY 2 DESC LIMIT 15", 'bar')

    c_trend = create_card('Динамика закупок по дням',
        "SELECT receipt_date AS \"Дата\", round(sum(zakup_price*qty)) AS \"Закуплено\" "
        "FROM bi.fact_receipt GROUP BY 1 ORDER BY 1", 'line')

    dash_id = create_dashboard('6. Поставщики и закупки (ГД+ОД)',
        'Объём закупок, маржинальность и качество поставок по поставщикам — материал для переговоров и пересмотра условий закупки.')
    layout_dashboard(dash_id, [
        (c_kpi_volume, 0, 0, 6, 4), (c_kpi_markup, 0, 6, 6, 4),
        (c_trend, 0, 12, 12, 8),
        (c_score, 8, 0, 24, 11),
        (c_top_volume, 19, 0, 8, 9), (c_top_markup, 19, 8, 8, 9), (c_top_writeoff, 19, 16, 8, 9),
    ])
    return dash_id


# ============================================================================
# DASHBOARD 7 — Ассортимент и категории (ABC-анализ)
# ============================================================================

def build_dashboard_assortment():
    print('\n=== Ассортимент и категории (ГД) ===')

    c_kpi_skus = create_card('Активных SKU в продажах',
        "SELECT count(distinct ware_id) AS \"SKU\" FROM bi.fact_sales", 'scalar')

    c_top_products = create_card('Топ-30 товаров по выручке',
        "SELECT p.name AS \"Товар\", p.manufacturer AS \"Производитель\", "
        "round(sum(s.price*s.qty)) AS \"Выручка\", "
        "round((100*sum((s.price-coalesce(s.zakup_price,s.price))*s.qty)/nullif(sum(s.price*s.qty),0))::numeric,2) AS \"Маржа %\", "
        "round(sum(s.qty)::numeric,0) AS \"Продано, шт\" "
        "FROM bi.fact_sales s JOIN bi.dim_product p ON p.ware_id=s.ware_id "
        "GROUP BY 1,2 ORDER BY 3 DESC LIMIT 30", 'table')

    abc_sql = """
WITH per_sku AS (
  SELECT ware_id, sum(price*qty) AS revenue
  FROM bi.fact_sales GROUP BY ware_id
),
ranked AS (
  SELECT ware_id, revenue,
         sum(revenue) OVER (ORDER BY revenue DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_revenue,
         sum(revenue) OVER () AS total_revenue,
         row_number() OVER (ORDER BY revenue DESC) AS rn
  FROM per_sku
)
SELECT rn AS "Ранг", p.name AS "Товар",
       round(revenue) AS "Выручка",
       round((100*cum_revenue/total_revenue)::numeric,1) AS "Накоп. доля выручки, %",
       CASE WHEN cum_revenue/total_revenue <= 0.8 THEN 'A'
            WHEN cum_revenue/total_revenue <= 0.95 THEN 'B'
            ELSE 'C' END AS "ABC-класс"
FROM ranked r JOIN bi.dim_product p ON p.ware_id=r.ware_id
ORDER BY rn LIMIT 200
"""
    c_abc = create_card('ABC-анализ товаров (Парето по выручке)', abc_sql, 'table',
        description='Класс A — товары, дающие первые 80% выручки; B — следующие 15%; C — остальные 5%. Показаны первые 200 позиций по рангу.')

    c_abc_summary = create_card('Сколько SKU дают 80% выручки (сводка по ABC)',
        """WITH per_sku AS (SELECT ware_id, sum(price*qty) AS revenue FROM bi.fact_sales GROUP BY ware_id),
ranked AS (
  SELECT ware_id, revenue,
         sum(revenue) OVER (ORDER BY revenue DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) / sum(revenue) OVER () AS cum_share
  FROM per_sku
)
SELECT CASE WHEN cum_share<=0.8 THEN 'A (первые 80% выручки)' WHEN cum_share<=0.95 THEN 'B (следующие 15%)' ELSE 'C (остальные 5%)' END AS "Класс",
       count(*) AS "Число SKU", round(sum(revenue)) AS "Выручка"
FROM ranked GROUP BY 1 ORDER BY 1""", 'table',
        description='Сколько именно товарных позиций стоит за каждой долей выручки — основа для решения об усечении хвоста ассортимента.')

    c_manufacturer_margin = create_card('Маржа % по топ-15 производителям',
        "SELECT p.manufacturer AS \"Производитель\", round(sum(s.price*s.qty)) AS \"Выручка\", "
        "round((100*sum((s.price-coalesce(s.zakup_price,s.price))*s.qty)/nullif(sum(s.price*s.qty),0))::numeric,2) AS \"Маржа %\" "
        "FROM bi.fact_sales s JOIN bi.dim_product p ON p.ware_id=s.ware_id WHERE p.manufacturer IS NOT NULL "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 15", 'bar')

    c_mnn_top = create_card('Топ-15 МНН (действующих веществ) по выручке',
        "SELECT p.mnn AS \"МНН\", round(sum(s.price*s.qty)) AS \"Выручка\" "
        "FROM bi.fact_sales s JOIN bi.dim_product p ON p.ware_id=s.ware_id WHERE p.mnn IS NOT NULL "
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 15", 'bar')

    c_high_rev_low_margin = create_card('Высокая выручка, но низкая маржа — кандидаты на пересмотр цены',
        """WITH per_sku AS (
  SELECT s.ware_id, sum(s.price*s.qty) AS revenue,
         100*sum((s.price-coalesce(s.zakup_price,s.price))*s.qty)/nullif(sum(s.price*s.qty),0) AS margin_pct
  FROM bi.fact_sales s GROUP BY s.ware_id
),
avg_margin AS (SELECT avg(margin_pct) AS m FROM per_sku)
SELECT p.name AS "Товар", round(ps.revenue) AS "Выручка", round(ps.margin_pct::numeric,2) AS "Маржа %"
FROM per_sku ps JOIN bi.dim_product p ON p.ware_id=ps.ware_id, avg_margin am
WHERE ps.revenue > (SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY revenue) FROM per_sku)
  AND ps.margin_pct < am.m
ORDER BY ps.revenue DESC LIMIT 30""", 'table',
        description='Товары из верхней четверти по выручке, но с маржой ниже среднесетевой — либо поднять цену, либо сменить поставщика.')

    dash_id = create_dashboard('7. Ассортимент и категории (ГД)',
        'ABC-анализ товарного портфеля: какие SKU реально делают выручку и маржу, где длинный низкомаржинальный хвост ассортимента.')
    layout_dashboard(dash_id, [
        (c_kpi_skus, 0, 0, 6, 4), (c_abc_summary, 0, 6, 18, 4),
        (c_manufacturer_margin, 4, 0, 12, 9), (c_mnn_top, 4, 12, 12, 9),
        (c_top_products, 13, 0, 24, 12),
        (c_high_rev_low_margin, 25, 0, 24, 11),
        (c_abc, 36, 0, 24, 14),
    ])
    return dash_id


def main():
    ids = {}
    ids['network'] = build_dashboard_network_overview()
    ids['pharmacy'] = build_dashboard_pharmacy_efficiency()
    ids['staff'] = build_dashboard_staff_efficiency()
    ids['stock'] = build_dashboard_stock_transfer()
    ids['basket'] = build_dashboard_basket_analysis()
    print('\nDASHBOARD IDS:', ids)
    with open(os.path.join(BASE, 'dashboard_ids.json'), 'w') as f:
        json.dump(ids, f)


if __name__ == '__main__':
    main()
