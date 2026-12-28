"""HTTP routes and validation for a single-user learning project."""
import os
import secrets
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path as PathParameter
from fastapi.security import APIKeyHeader
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

Status = Literal['applied', 'interview', 'offer', 'rejected', 'withdrawn']


class NewApplication(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra='forbid',
        json_schema_extra={'examples': [{
            'company': 'Example Ltd', 'role': 'Python Intern',
            'applied_on': '2026-11-09', 'status': 'applied',
        }]},
    )
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    applied_on: date
    status: Status = 'applied'


class Application(NewApplication):
    model_config = ConfigDict(json_schema_extra={'examples': [{
        'id': 1, 'company': 'Example Ltd', 'role': 'Python Intern',
        'applied_on': '2026-11-09', 'status': 'applied',
    }]})
    id: int


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Status


def create_app(database_path=None, *, database_url=None, api_key=None):
    """Allow tests to use disposable databases instead of personal records.

    Environment settings apply only when no database is passed in, so a test
    or demo can never reach the configured database by accident.
    """
    if database_path is None and database_url is None:
        database_url = os.getenv('DATABASE_URL')
        api_key = api_key or os.getenv('API_KEY')
    database = Path(database_path or os.getenv('APPLICATIONS_DB', 'applications.db'))
    id_column = ('INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY'
                 if database_url else 'INTEGER PRIMARY KEY')

    def sql(query):
        """SQLite marks parameters with ?, psycopg with %s."""
        return query.replace('?', '%s') if database_url else query

    @contextmanager
    def connect():
        if database_url:
            # Commits on success, rolls back on error, and always closes.
            with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=10) as connection:
                yield connection
            return
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @asynccontextmanager
    async def lifespan(api):
        if database_url and not api_key:
            raise RuntimeError('Set API_KEY before using DATABASE_URL.')
        if not database_url:
            database.parent.mkdir(parents=True, exist_ok=True)
        with connect() as connection:
            connection.execute(f'''CREATE TABLE IF NOT EXISTS applications (
                id {id_column},
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                applied_on TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN
                    ('applied','interview','offer','rejected','withdrawn'))
            )''')
        yield

    api = FastAPI(title='Job Application API', version='0.2.0', lifespan=lifespan)
    key_header = APIKeyHeader(name='X-API-Key', auto_error=False)

    def require_key(supplied: Annotated[str | None, Depends(key_header)]):
        """Protect records when a key is configured; compare in constant time."""
        if api_key and not secrets.compare_digest((supplied or '').encode(), api_key.encode()):
            raise HTTPException(status_code=401, detail='Missing or invalid API key')

    protected = [Depends(require_key)]

    @api.get('/health', response_model=dict[str, str])
    def health():
        try:
            with connect() as connection:
                connection.execute('SELECT 1 FROM applications LIMIT 1')
        except (sqlite3.Error, psycopg.Error):
            raise HTTPException(status_code=503, detail='Database unavailable') from None
        return {'status': 'ok'}

    @api.post('/applications', response_model=Application, status_code=201, dependencies=protected)
    def add_application(application: NewApplication):
        with connect() as connection:
            row = connection.execute(
                sql('INSERT INTO applications(company,role,applied_on,status)'
                    ' VALUES(?,?,?,?) RETURNING id'),
                (application.company, application.role,
                 application.applied_on.isoformat(), application.status),
            ).fetchone()
            return {'id': row['id'], **application.model_dump()}

    @api.get('/applications', response_model=list[Application], dependencies=protected)
    def list_applications(
        status: Status | None = None,
        company: str | None = None,
        applied_from: date | None = None,
        applied_to: date | None = None,
    ):
        if applied_from and applied_to and applied_from > applied_to:
            raise HTTPException(status_code=422, detail='applied_from must not exceed applied_to')
        query = 'SELECT * FROM applications'
        conditions = []
        parameters = []
        if status is not None:
            conditions.append('status=?')
            parameters.append(status)
        if company is not None:
            conditions.append('LOWER(company) = LOWER(?)')
            parameters.append(company.strip())
        if applied_from is not None:
            conditions.append('applied_on >= ?')
            parameters.append(applied_from.isoformat())
        if applied_to is not None:
            conditions.append('applied_on <= ?')
            parameters.append(applied_to.isoformat())
        if conditions:
            query += ' WHERE ' + ' AND '.join(conditions)
        query += ' ORDER BY applied_on DESC, id DESC'
        with connect() as connection:
            return [dict(row) for row in connection.execute(sql(query), parameters)]

    @api.patch('/applications/{application_id}/status', response_model=Application, dependencies=protected)
    def update_status(application_id: Annotated[int, PathParameter(gt=0)], update: StatusUpdate):
        with connect() as connection:
            cursor = connection.execute(
                sql('UPDATE applications SET status=? WHERE id=?'),
                (update.status, application_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail='Application not found')
            return dict(connection.execute(
                sql('SELECT * FROM applications WHERE id=?'), (application_id,)
            ).fetchone())

    @api.get('/applications/{application_id}', response_model=Application, dependencies=protected)
    def get_application(application_id: Annotated[int, PathParameter(gt=0)]):
        with connect() as connection:
            row = connection.execute(
                sql('SELECT * FROM applications WHERE id=?'), (application_id,)
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail='Application not found')
        return dict(row)

    @api.get('/reports/status-counts', response_model=dict[str, int], dependencies=protected)
    def status_counts():
        with connect() as connection:
            rows = connection.execute(
                'SELECT status, COUNT(*) AS total FROM applications GROUP BY status'
            )
            return {row['status']: row['total'] for row in rows}

    return api


app = create_app()
