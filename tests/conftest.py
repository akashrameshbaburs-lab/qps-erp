import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-1234567890-32bytes!!"
os.environ["RATE_LIMIT_PER_MINUTE"] = "10000"

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.core.security import hash_password
from app.models.models import User

engine = create_engine(
    "sqlite+pysqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
        session.commit()
    finally:
        session.close()

@pytest.fixture()
def client(db):
    def override_get_db():
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

def make_user(db, email, role, password="Pass@12345"):
    u = User(email=email, full_name=role.title(), password_hash=hash_password(password), role=role, is_active=True)
    db.add(u); db.commit(); db.refresh(u)
    return u

def auth_header(client, email, password):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture()
def admin_headers(client, db):
    make_user(db, "admin@example.com", "ADMIN")
    return auth_header(client, "admin@example.com", "Pass@12345")

@pytest.fixture()
def manager_headers(client, db):
    make_user(db, "manager@example.com", "MANAGER")
    return auth_header(client, "manager@example.com", "Pass@12345")

@pytest.fixture()
def clerk_headers(client, db):
    make_user(db, "clerk@example.com", "CLERK")
    return auth_header(client, "clerk@example.com", "Pass@12345")


