import sys, io, os, csv, time, datetime
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', line_buffering=True)

import psycopg2
import openpyxl

BASE = os.path.dirname(os.path.dirname(__file__))
DATA = os.path.join(BASE, 'data')

# Реальные значения — в credentials.local.md (gitignored) либо задайте через env:
# PGBI_HOST / PGBI_PORT / PGBI_DB / PGBI_USER / PGBI_PASSWORD
CONN_ARGS = dict(
    host=os.environ.get('PGBI_HOST', '127.0.0.1'),
    port=int(os.environ.get('PGBI_PORT', 5432)),
    dbname=os.environ.get('PGBI_DB', 'pharmacy_bi'),
    user=os.environ.get('PGBI_USER', 'postgres'),
    password=os.environ.get('PGBI_PASSWORD', '<your-postgres-password>'),
)


def connect():
    conn = psycopg2.connect(**CONN_ARGS)
    conn.autocommit = False
    return conn


def num(s):
    if s is None:
        return None
    s = str(s).strip()
    if s == '':
        return None
    s = s.replace(' ', '').replace('\xa0', '').replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return None


def parse_ts(s):
    s = (s or '').strip()
    if not s:
        return None
    try:
        return datetime.datetime.strptime(s, '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None


def parse_ddmmyyyy(s):
    s = (s or '').strip()
    if not s:
        return None
    try:
        return datetime.datetime.strptime(s, '%d.%m.%Y').date()
    except ValueError:
        return None


class GenFile(io.TextIOBase):
    """Wrap a generator of str lines into a file-like object for copy_expert."""
    def __init__(self, gen):
        self._gen = gen
        self._buf = ''

    def readable(self):
        return True

    def read(self, size=-1):
        while size < 0 or len(self._buf) < size:
            try:
                self._buf += next(self._gen)
            except StopIteration:
                break
        if size < 0:
            out, self._buf = self._buf, ''
        else:
            out, self._buf = self._buf[:size], self._buf[size:]
        return out


def copy_rows(cur, table, columns, row_gen):
    def gen():
        for row in row_gen:
            yield '\t'.join('\\N' if v is None else str(v).replace('\\', '\\\\').replace('\t', ' ').replace('\n', ' ').replace('\r', ' ') for v in row) + '\n'
    f = GenFile(gen())
    cur.copy_expert(f"COPY bi.{table} ({','.join(columns)}) FROM STDIN WITH (FORMAT text)", f)


# ============================================================ dim_pharmacy
def load_dim_pharmacy(cur):
    t0 = time.time()
    info = {}  # code -> dict

    wb = openpyxl.load_workbook(os.path.join(DATA, '05_справочник_аптек.xlsx'), read_only=True, data_only=True)
    ws = wb.active
    for row in ws.iter_rows(min_row=2, values_only=True):
        code = row[0]
        if code is None:
            continue
        code = int(str(code).strip())
        d = info.setdefault(code, {})
        if row[1]: d['name'] = str(row[1]).strip()
        if row[2]: d['address'] = str(row[2]).strip()
        if row[3]: d['legal_entity'] = str(row[3]).strip()
        if row[4]: d['price_region'] = str(row[4]).strip()
        if row[5]: d['area'] = str(row[5]).strip()
        if row[6]: d['city'] = str(row[6]).strip()
    wb.close()

    wb = openpyxl.load_workbook(os.path.join(DATA, '06_справочник_аптек_коды.xlsx'), read_only=True, data_only=True)
    ws = wb.active
    for row in ws.iter_rows(min_row=2, values_only=True):
        code = row[0]
        if code is None:
            continue
        code = int(str(code).strip())
        d = info.setdefault(code, {})
        if row[1]:
            d['name'] = str(row[1]).strip()  # prefer this canonical name
    wb.close()

    wb = openpyxl.load_workbook(os.path.join(DATA, '07_справочник_аптек_города.xlsx'), read_only=True, data_only=True)
    ws = wb.active
    for row in ws.iter_rows(min_row=2, values_only=True):
        code = row[0]
        if code is None:
            continue
        code = int(str(code).strip())
        d = info.setdefault(code, {})
        if not d.get('name') and row[1]:
            d['name'] = str(row[1]).strip()
        if row[2]:
            d['city'] = str(row[2]).strip()
    wb.close()

    def rows():
        for code, d in info.items():
            yield (code, d.get('name') or f'Аптека {code}', d.get('address'), d.get('legal_entity'),
                   d.get('price_region'), d.get('area'), d.get('city'))

    copy_rows(cur, 'dim_pharmacy', ['pharmacy_id', 'name', 'address', 'legal_entity', 'price_region', 'area', 'city'], rows())
    print(f'dim_pharmacy: {len(info)} rows in {time.time()-t0:.1f}s')
    return set(info.keys())


# ============================================================= dim_product
def load_dim_product_catalog(cur):
    t0 = time.time()
    known = {}
    wb = openpyxl.load_workbook(os.path.join(DATA, '03_справочник_товаров.xlsx'), read_only=True, data_only=True)
    ws = wb.active
    for row in ws.iter_rows(min_row=2, values_only=True):
        ware_id = row[0]
        if not ware_id:
            continue
        ware_id = str(ware_id).strip()
        name = (row[1] or '').strip()
        manufacturer = (row[2] or '').strip() or None
        country = (row[3] or '').strip() or None
        barcode = str(row[4]).strip() if row[4] not in (None, '') else None
        mnn = (row[5] or '').strip() or None
        known[ware_id] = (name, manufacturer, country, barcode, mnn)
    wb.close()

    def rows():
        for ware_id, (name, manufacturer, country, barcode, mnn) in known.items():
            yield (ware_id, name, manufacturer, country, barcode, mnn, 'true')

    copy_rows(cur, 'dim_product', ['ware_id', 'name', 'manufacturer', 'country', 'barcode', 'mnn', 'is_from_catalog'], rows())
    print(f'dim_product (catalog): {len(known)} rows in {time.time()-t0:.1f}s')
    return set(known.keys())


def add_placeholder_products(cur, extra):
    """extra: dict ware_id -> name"""
    if not extra:
        return

    def rows():
        for ware_id, name in extra.items():
            yield (ware_id, name or ware_id, None, None, None, None, 'false')

    copy_rows(cur, 'dim_product', ['ware_id', 'name', 'manufacturer', 'country', 'barcode', 'mnn', 'is_from_catalog'], rows())
    print(f'dim_product (placeholders): {len(extra)} rows added')


# ============================================================ sales/receipt
def read_flat_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter=';')
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        for row in reader:
            yield idx, row


def load_sales_and_receipt(cur, known_pharmacy, known_product):
    t0 = time.time()
    suppliers = {}   # name -> id (temp, will insert after)
    employees = {}   # owner_id -> username
    extra_products = {}  # ware_id -> name

    bad_sales = 0
    sales_rows = []
    for idx, row in read_flat_csv(os.path.join(DATA, '01_продажи_апрель_2023.csv')):
        if row[idx['TIP_DOCUMENTA']] != 'Чек ККМ':
            continue
        ts = parse_ts(row[idx['DATA']])
        if ts is None:
            continue
        ware_id = row[idx['WARE_ID']].strip()
        price = num(row[idx['DD_PRICE']])
        qty = num(row[idx['QUANT']])
        if not ware_id or price is None or qty is None:
            bad_sales += 1
            continue
        aptека_id = int(row[idx['APTEKA_ID']])
        owner_id = int(row[idx['OWNER_ID']]) if row[idx['OWNER_ID']].strip() else None
        username = row[idx['USERNAME']].strip() or None
        supplier = row[idx['POSTAVSHIK']].strip() or None
        ware_name = row[idx['WARE_NAME']].strip()
        zakup = num(row[idx['PRICE_ZAKUP']])
        expiry = None
        g = row[idx['GODENDO']].strip()
        if g:
            try:
                expiry = datetime.datetime.strptime(g[:10], '%Y-%m-%d').date()
            except ValueError:
                expiry = None
        doc_num = row[idx['DOCNUM']].strip()

        if owner_id is not None and owner_id not in employees:
            employees[owner_id] = username
        if supplier and supplier not in suppliers:
            suppliers[supplier] = None
        if ware_id not in known_product and ware_id not in extra_products:
            extra_products[ware_id] = ware_name

        sales_rows.append((ts, ts.date(), aptека_id, owner_id, supplier, doc_num, ware_id, price, qty, zakup, expiry))

    bad_receipt = 0
    receipt_rows = []
    for idx, row in read_flat_csv(os.path.join(DATA, '02_приход_апрель_2023.csv')):
        if row[idx['TIP_DOCUMENTA']] != 'Приход от поставщика':
            continue
        ts = parse_ts(row[idx['DATA']])
        if ts is None:
            continue
        ware_id = row[idx['WARE_ID']].strip()
        price = num(row[idx['DD_PRICE']])
        qty = num(row[idx['QUANT']])
        if not ware_id or price is None or qty is None:
            bad_receipt += 1
            continue
        aptека_id = int(row[idx['APTEKA_ID']])
        supplier = row[idx['POSTAVSHIK']].strip() or None
        ware_name = row[idx['WARE_NAME']].strip()
        zakup = num(row[idx['PRICE_ZAKUP']])
        expiry = None
        g = row[idx['GODENDO']].strip()
        if g:
            try:
                expiry = datetime.datetime.strptime(g[:10], '%Y-%m-%d').date()
            except ValueError:
                expiry = None
        doc_num = row[idx['DOCNUM']].strip()

        if supplier and supplier not in suppliers:
            suppliers[supplier] = None
        if ware_id not in known_product and ware_id not in extra_products:
            extra_products[ware_id] = ware_name

        receipt_rows.append((ts, ts.date(), aptека_id, supplier, doc_num, ware_id, price, qty, zakup, expiry))

    print(f'parsed sales={len(sales_rows)} (bad skipped={bad_sales}) receipt={len(receipt_rows)} (bad skipped={bad_receipt}) suppliers={len(suppliers)} employees={len(employees)} extra_products={len(extra_products)} in {time.time()-t0:.1f}s')
    return sales_rows, receipt_rows, suppliers, employees, extra_products


def scan_stock_new_dims(known_pharmacy, known_product, suppliers):
    """Single streaming pass over the big daily-stock file to discover any
    additional suppliers / products not yet known from sales & receipt."""
    t0 = time.time()
    path = os.path.join(DATA, '13_ежедневные_остатки_апрель_2023.csv')
    new_suppliers = set()
    new_products = {}
    n = 0
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter=';')
        header = next(reader)
        idx = {name: i for i, name in enumerate(header)}
        for row in reader:
            n += 1
            sup = row[idx['Поставщик']].strip()
            if sup and sup not in suppliers and sup not in new_suppliers:
                new_suppliers.add(sup)
            ware_id = row[idx['WARE_ID']].strip()
            if ware_id not in known_product and ware_id not in new_products:
                new_products[ware_id] = row[idx['Товар']].strip()
    print(f'stock scan: {n} rows, new_suppliers={len(new_suppliers)} new_products={len(new_products)} in {time.time()-t0:.1f}s')
    return new_suppliers, new_products


def load_dim_supplier(cur, supplier_names):
    def rows():
        for name in supplier_names:
            yield (name,)
    copy_rows(cur, 'dim_supplier', ['name'], rows())
    cur.execute('SELECT name, supplier_id FROM bi.dim_supplier')
    return dict(cur.fetchall())


def load_dim_employee(cur, employees):
    def rows():
        for owner_id, username in employees.items():
            yield (owner_id, username)
    copy_rows(cur, 'dim_employee', ['owner_id', 'username'], rows())
    print(f'dim_employee: {len(employees)} rows')


def load_fact_sales(cur, sales_rows, supplier_ids):
    def rows():
        for ts, d, aptека_id, owner_id, supplier, doc_num, ware_id, price, qty, zakup, expiry in sales_rows:
            sid = supplier_ids.get(supplier) if supplier else None
            yield (ts, d, aptека_id, owner_id, sid, doc_num, ware_id, price, qty, zakup, expiry)
    copy_rows(cur, 'fact_sales',
              ['sale_ts', 'sale_date', 'pharmacy_id', 'owner_id', 'supplier_id', 'doc_num', 'ware_id', 'price', 'qty', 'zakup_price', 'expiry_date'],
              rows())
    print(f'fact_sales: {len(sales_rows)} rows loaded')


def load_fact_receipt(cur, receipt_rows, supplier_ids):
    def rows():
        for ts, d, aptека_id, supplier, doc_num, ware_id, price, qty, zakup, expiry in receipt_rows:
            sid = supplier_ids.get(supplier) if supplier else None
            yield (ts, d, aptека_id, sid, doc_num, ware_id, price, qty, zakup, expiry)
    copy_rows(cur, 'fact_receipt',
              ['receipt_ts', 'receipt_date', 'pharmacy_id', 'supplier_id', 'doc_num', 'ware_id', 'price', 'qty', 'zakup_price', 'expiry_date'],
              rows())
    print(f'fact_receipt: {len(receipt_rows)} rows loaded')


def load_fact_daily_stock(cur, supplier_ids):
    t0 = time.time()
    path = os.path.join(DATA, '13_ежедневные_остатки_апрель_2023.csv')

    def rows():
        with open(path, encoding='utf-8-sig', newline='') as f:
            reader = csv.reader(f, delimiter=';')
            header = next(reader)
            idx = {name: i for i, name in enumerate(header)}
            skipped = 0
            for row in reader:
                d = parse_ddmmyyyy(row[idx['Дата']])
                ware_id = row[idx['WARE_ID']].strip()
                pid = row[idx['G$PROFILE_ID']].strip()
                if d is None or not ware_id or not pid:
                    skipped += 1
                    continue
                aptека_id = int(pid)
                sup = row[idx['Поставщик']].strip()
                sid = supplier_ids.get(sup) if sup else None
                qty_start = num(row[idx['Остаток на начало дня']]) or 0
                qty_in = num(row[idx['Приход (шт)']]) or 0
                qty_sold = num(row[idx['Продажи (шт)']]) or 0
                qty_return = num(row[idx['Возвраты (шт)']]) or 0
                qty_writeoff = num(row[idx['Списания (шт)']]) or 0
                qty_tin = num(row[idx['Приход перемещение (шт)']]) or 0
                qty_tout = num(row[idx['Расход перемещение (шт)']]) or 0
                qty_end = num(row[idx['Остаток на конец дня']]) or 0
                cost = num(row[idx['Закупочная цена']])
                retail = num(row[idx['Розничная цена']])
                yield (d, aptека_id, ware_id, sid, qty_start, qty_in, qty_sold, qty_return,
                       qty_writeoff, qty_tin, qty_tout, qty_end, cost, retail)
            print(f'  stock rows skipped (bad key): {skipped}')

    copy_rows(cur, 'fact_daily_stock',
              ['stock_date', 'pharmacy_id', 'ware_id', 'supplier_id', 'qty_start', 'qty_in', 'qty_sold',
               'qty_return', 'qty_writeoff', 'qty_transfer_in', 'qty_transfer_out', 'qty_end', 'cost_price', 'retail_price'],
              rows())
    print(f'fact_daily_stock loaded in {time.time()-t0:.1f}s')


# ============================================================== kaspi
KASPI_FILES = [
    '08_юрлицо_001_kaspi_апрель_2023.xlsx',
    '09_юрлицо_002_kaspi_апрель_2023.xlsx',
    '10_юрлицо_003_kaspi_апрель_2023.xlsx',
    '11_юрлицо_004_kaspi_апрель_2023.xlsx',
    '12_юрлицо_005_kaspi_апрель_2023.xlsx',
]


def load_kaspi(cur):
    t0 = time.time()
    entities = {}
    all_rows = []
    for fn in KASPI_FILES:
        wb = openpyxl.load_workbook(os.path.join(DATA, fn), read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        r0 = next(it)  # title
        next(it)  # blank
        r_period = next(it)
        r_iin = next(it)
        r_name = next(it)
        next(it)  # blank
        header = next(it)
        legal_entity = str(r_name[2]).strip()
        iin = str(r_iin[2]).strip()
        entities[legal_entity] = iin

        for row in it:
            if row is None or row[9] is None:  # Номер заказа empty -> skip
                continue
            op_date = None
            if row[10]:
                try:
                    op_date = datetime.datetime.strptime(str(row[10]).strip(), '%d.%m.%Y').date()
                except ValueError:
                    op_date = None
            op_time = None
            if row[11]:
                v = row[11]
                if isinstance(v, datetime.time):
                    op_time = v
                else:
                    try:
                        op_time = datetime.datetime.strptime(str(v).strip(), '%H:%M:%S').time()
                    except ValueError:
                        op_time = None
            all_rows.append((
                legal_entity, row[1], row[2], row[3], row[4], row[9],
                op_date, op_time, row[13], row[14], row[15], row[17], row[18],
                row[19], row[20], row[21], row[22], row[23], row[24]
            ))
        wb.close()
        print(f'  {fn}: read ok, legal_entity={legal_entity}')

    def entity_rows():
        for name, iin in entities.items():
            yield (name, iin)
    copy_rows(cur, 'dim_legal_entity', ['legal_entity', 'iin_bin'], entity_rows())

    def rows():
        for r in all_rows:
            yield r
    copy_rows(cur, 'fact_kaspi_payment',
              ['legal_entity', 'point_address', 'point_id', 'terminal_id', 'brand', 'order_num',
               'op_date', 'op_time', 'op_type', 'payment_type', 'payment_type2', 'card_bank', 'mps',
               'amount', 'amount_settled', 'commission_amount', 'commission_pct', 'card_commission_amount', 'card_commission_pct'],
              rows())
    print(f'fact_kaspi_payment: {len(all_rows)} rows, {len(entities)} legal entities, in {time.time()-t0:.1f}s')


def main():
    conn = connect()
    cur = conn.cursor()
    try:
        known_pharmacy = load_dim_pharmacy(cur)
        known_product = load_dim_product_catalog(cur)
        conn.commit()

        sales_rows, receipt_rows, suppliers, employees, extra_products = load_sales_and_receipt(cur, known_pharmacy, known_product)

        new_sup, new_prod = scan_stock_new_dims(known_pharmacy, known_product, suppliers)
        for s in new_sup:
            suppliers[s] = None
        for wid, name in new_prod.items():
            if wid not in extra_products:
                extra_products[wid] = name

        add_placeholder_products(cur, extra_products)
        supplier_ids = load_dim_supplier(cur, list(suppliers.keys()))
        load_dim_employee(cur, employees)
        conn.commit()

        load_fact_sales(cur, sales_rows, supplier_ids)
        load_fact_receipt(cur, receipt_rows, supplier_ids)
        conn.commit()
        del sales_rows, receipt_rows

        load_fact_daily_stock(cur, supplier_ids)
        conn.commit()

        load_kaspi(cur)
        conn.commit()

        print('ALL LOADED OK')
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == '__main__':
    main()
