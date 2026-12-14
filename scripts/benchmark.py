"""Micro-benchmark for core read/write paths (local, SQLite)."""
import os, sys, time, statistics, json
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.setdefault('DATABASE_URL','sqlite:///./bench.db')
os.environ.setdefault('SECRET_KEY','bench-secret-key-1234567890-32bytes!!')
os.environ.setdefault('APP_ENV','test')
os.environ.setdefault('RATE_LIMIT_PER_MINUTE','100000')
from fastapi.testclient import TestClient
from app.main import app
from app.db.base import Base
from app.db.session import engine

def run(n=200):
    if os.path.exists('bench.db'): os.remove('bench.db')
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    c = TestClient(app)
    from app.db.session import SessionLocal
    from app.models.models import User
    from app.core.security import hash_password
    db = SessionLocal()
    db.add(User(email='admin@bench.example.com', full_name='Admin', password_hash=hash_password('Admin@12345'), role='ADMIN'))
    db.commit(); db.close()
    token = c.post('/api/v1/auth/login', json={'email':'admin@bench.example.com','password':'Admin@12345'}).json()['access_token']
    h = {'Authorization': f'Bearer {token}'}
    c.post('/api/v1/warehouses', json={'code':'W1','name':'Main','location':'X'}, headers=h)
    c.post('/api/v1/suppliers', json={'code':'S1','name':'Sup','email':'s@e.com','payment_terms_days':30}, headers=h)
    c.post('/api/v1/customers', json={'code':'C1','name':'Cust','email':'c@e.com','phone':'1','credit_limit':'100000'}, headers=h)
    c.post('/api/v1/products', json={'sku':'P1','name':'Prod','category':'Cat','unit_price':'100.00','tax_rate':'0','reorder_level':0}, headers=h)
    c.post('/api/v1/stock-movements', json={'warehouse_id':1,'product_id':1,'qty_delta':100000,'reason':'ADJUSTMENT','ref_type':'SEED'}, headers=h)

    def timeit(fn, count):
        samples = []
        for _ in range(count):
            t = time.perf_counter(); fn(); samples.append((time.perf_counter()-t)*1000)
        return {'count':count,'avg_ms':round(statistics.mean(samples),2),'p95_ms':round(statistics.quantiles(samples,n=20)[18],2),'max_ms':round(max(samples),2)}

    i = {'n':0}
    def create_so():
        i['n']+=1
        so = {'so_number':f'SO-B-{i["n"]}','customer_id':1,'warehouse_id':1,'order_date':str(date.today()),'lines':[{'product_id':1,'qty':1,'unit_price':'100.00','tax_rate':'0'}]}
        r = c.post('/api/v1/sales-orders', json=so, headers=h)
        assert r.status_code == 201
        sid = r.json()['id']
        r2 = c.post(f'/api/v1/sales-orders/{sid}/confirm', headers=h)
        assert r2.status_code == 200

    results = {
        'healthz': timeit(lambda: c.get('/healthz'), 200),
        'create_and_confirm_sales_order': timeit(create_so, n),
        'list_products': timeit(lambda: c.get('/api/v1/products?page=1&page_size=20', headers=h), 200),
        'report_sales_by_month': timeit(lambda: c.get('/api/v1/reports/sales-by-month', headers=h), 200),
    }
    print(json.dumps(results, indent=2))
    return results

if __name__ == '__main__':
    run()
