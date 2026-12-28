import os

import psycopg
import pytest
from fastapi.testclient import TestClient
from app.main import create_app


KEY = 'test-only-key'


@pytest.fixture(params=['sqlite', 'postgresql'])
def client(request, tmp_path):
    """Run each test on SQLite, and on PostgreSQL when a test server is set."""
    if request.param == 'sqlite':
        app = create_app(tmp_path / 'test.db')
    else:
        url = os.getenv('TEST_DATABASE_URL')
        if not url:
            pytest.skip('TEST_DATABASE_URL is not set')
        with psycopg.connect(url) as connection:
            connection.execute('DROP TABLE IF EXISTS applications')
        app = create_app(database_url=url, api_key=KEY)
    with TestClient(app, headers={'X-API-Key': KEY}) as client:
        yield client


def record(**changes):
    return {'company': 'Example Ltd', 'role': 'Python Intern',
            'applied_on': '2026-11-09', **changes}


def test_create_and_list(client):
    assert client.get('/applications').json() == []
    response = client.post('/applications', json=record(company=' Example Ltd '))
    assert response.status_code == 201
    assert response.json() == {'id': 1, **record(), 'status': 'applied'}
    assert client.get('/applications').json() == [response.json()]


def test_update_and_filter(client):
    client.post('/applications', json=record())
    client.post('/applications', json=record(company='Other Ltd'))
    response = client.patch('/applications/1/status', json={'status': 'interview'})
    assert response.status_code == 200
    assert response.json()['company'] == 'Example Ltd'
    assert response.json()['status'] == 'interview'
    assert [r['id'] for r in client.get('/applications?status=interview').json()] == [1]
    assert [r['id'] for r in client.get('/applications?status=applied').json()] == [2]


@pytest.mark.parametrize('changes', [
    {'company': '   '}, {'role': ''}, {'company': 'a' * 121},
    {'applied_on': '2026-02-30'}, {'status': 'unknown'}, {'unexpected': True},
])
def test_invalid_creation_does_not_write(client, changes):
    assert client.post('/applications', json=record(**changes)).status_code == 422
    assert client.get('/applications').json() == []


def test_invalid_updates_leave_record_unchanged(client):
    original = client.post('/applications', json=record()).json()
    for body in [{'status': 'unknown'}, {'status': None}, {}, {'status': 'offer', 'role': 'CEO'}]:
        assert client.patch('/applications/1/status', json=body).status_code == 422
    assert client.get('/applications').json() == [original]


def test_missing_and_invalid_ids(client):
    assert client.patch('/applications/999/status', json={'status': 'offer'}).status_code == 404
    for identity in ['0', '-1', 'abc']:
        assert client.patch(f'/applications/{identity}/status', json={'status': 'offer'}).status_code == 422
    assert client.get('/applications?status=unknown').status_code == 422


def test_persistence_across_app_restarts(tmp_path):
    database = tmp_path / 'nested' / 'persistent.db'
    with TestClient(create_app(database)) as first:
        first.post('/applications', json=record())
    with TestClient(create_app(database)) as second:
        assert second.get('/applications').json()[0]['company'] == 'Example Ltd'


def test_sql_looking_text_is_data_and_results_are_ordered(client):
    suspicious = "Company'); DROP TABLE applications;--"
    client.post('/applications', json=record(company=suspicious, applied_on='2026-01-01'))
    client.post('/applications', json=record())
    rows = client.get('/applications').json()
    assert [row['id'] for row in rows] == [2, 1]
    assert rows[1]['company'] == suspicious


def test_openapi_documents_endpoints(client):
    schema = client.get('/openapi.json').json()
    assert 'post' in schema['paths']['/applications']
    assert 'patch' in schema['paths']['/applications/{application_id}/status']


def test_get_one_application(client):
    created = client.post('/applications', json=record()).json()
    assert client.get(f"/applications/{created['id']}").json() == created
    assert client.get('/applications/999').status_code == 404
    assert client.get('/applications/0').status_code == 422


def test_status_counts(client):
    assert client.get('/reports/status-counts').json() == {}
    for status in ['applied', 'offer', 'applied']:
        client.post('/applications', json=record(status=status))
    assert client.get('/reports/status-counts').json() == {'applied': 2, 'offer': 1}


def test_report_after_last_application_leaves_status(client):
    created = client.post('/applications', json=record()).json()
    response = client.patch(f"/applications/{created['id']}/status", json={'status': 'interview'})
    assert response.status_code == 200
    assert client.get('/reports/status-counts').json() == {'interview': 1}


def test_company_filter_combines_with_status(client):
    for company, status in [('Acme', 'offer'), ('Acme', 'applied'), ('Acme Labs', 'offer')]:
        client.post('/applications', json=record(company=company, status=status))
    matches = client.get('/applications', params={'company': ' acme '}).json()
    assert [row['id'] for row in matches] == [2, 1]
    offers = client.get('/applications', params={'company': 'ACME', 'status': 'offer'}).json()
    assert [row['id'] for row in offers] == [1]


def test_application_date_range(client):
    for day in ['2026-01-31', '2026-02-01', '2026-02-28', '2026-03-01']:
        client.post('/applications', json=record(applied_on=day))
    response = client.get('/applications', params={
        'applied_from': '2026-02-01', 'applied_to': '2026-02-28',
        'company': 'Example Ltd', 'status': 'applied',
    })
    assert response.status_code == 200
    assert [row['id'] for row in response.json()] == [3, 2]
    assert len(client.get('/applications?applied_from=2026-02-28').json()) == 2
    assert len(client.get('/applications?applied_to=2026-02-01').json()) == 2
    assert client.get('/applications?applied_from=2027-01-01').json() == []


@pytest.mark.parametrize('query', [
    'applied_from=invalid', 'applied_to=2026-02-30',
    'applied_from=2026-03-01&applied_to=2026-02-01',
])
def test_invalid_date_range(client, query):
    assert client.get('/applications?' + query).status_code == 422


def test_health_checks_database_without_creating_applications(client):
    assert client.get('/health').status_code == 200
    assert client.get('/health').json() == {'status': 'ok'}
    assert client.get('/applications').json() == []


def test_health_does_not_report_ok_for_missing_table(tmp_path):
    import sqlite3

    database = tmp_path / 'health.db'
    with TestClient(create_app(database), raise_server_exceptions=False) as client:
        with sqlite3.connect(database) as connection:
            connection.execute('DROP TABLE applications')
        response = client.get('/health')
        assert response.status_code == 503
        assert response.json() == {'detail': 'Database unavailable'}


def test_openapi_creation_example_can_be_submitted(client):
    schemas = client.get('/openapi.json').json()['components']['schemas']
    example = schemas['NewApplication']['examples'][0]
    response = client.post('/applications', json=example)
    assert response.status_code == 201
    assert response.json() == schemas['Application']['examples'][0]


def test_records_require_the_configured_key(tmp_path):
    with TestClient(create_app(tmp_path / 'private.db', api_key=KEY)) as client:
        for headers in [{}, {'X-API-Key': 'wrong'}, {'X-API-Key': 'é'.encode()}]:
            assert client.get('/applications', headers=headers).status_code == 401
            assert client.get('/applications/1', headers=headers).status_code == 401
            assert client.get('/reports/status-counts', headers=headers).status_code == 401
            assert client.post('/applications', json=record(), headers=headers).status_code == 401
            assert client.patch('/applications/1/status', json={'status': 'offer'},
                                headers=headers).status_code == 401
        assert client.get('/health').status_code == 200
        assert client.get('/applications', headers={'X-API-Key': KEY}).json() == []


def test_hosted_database_refuses_to_start_without_a_key(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql://unused.invalid/none')
    monkeypatch.delenv('API_KEY', raising=False)
    with pytest.raises(RuntimeError, match='API_KEY'):
        with TestClient(create_app()):
            pass
