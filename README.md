# Job Application API

A small FastAPI learning project for recording internship applications.
Python 3.12 is the development baseline. It follows the Python Expense Tracker:
SQLite and validation remain familiar while HTTP requests replace CLI commands.

## Run on Windows

Open PowerShell in this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1
```

Open http://127.0.0.1:8000/docs to try the API. Stop the server with Ctrl+C.
The database is `applications.db` in the working directory. Set `APPLICATIONS_DB`
to use another path. Personal databases and environment files are ignored by Git.

| Request | Purpose | Success |
| --- | --- | --- |
| `POST /applications` | Add an application | 201 |
| `GET /applications` | List newest application dates first | 200 |
| `GET /applications?company=Acme` | Find applications for one company | 200 |
| `GET /applications?status=interview` | Filter by status | 200 |
| `GET /applications/{id}` | Look up one application by its returned ID | 200 |
| `GET /reports/status-counts` | Count applications in each occupied status | 200 |
| `PATCH /applications/1/status` | Update only the status | 200 |

Example creation body:

```json
{"company":"Example Ltd","role":"Python Intern","applied_on":"2026-11-09"}
```

Example update body: `{"status":"interview"}`.
Statuses: `applied`, `interview`, `offer`, `rejected`, `withdrawn`.
Invalid input returns 422; updating a missing application returns 404.
Company and role are trimmed, required, and limited to 120 characters.
Unknown body fields are rejected to catch misspelled inputs.

To try the report in `/docs`, create an application, copy its returned ID, and update its status to `interview`. Fetch it by ID and open `/reports/status-counts`. On a fresh database the report now returns `{"interview": 1}`. An empty database returns `{}`.

## Verify

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use disposable databases and cover creation, listing, filters, status
updates, invalid requests, persistence, SQL-looking text, and API documentation.

The same API tests also run on PostgreSQL when `TEST_DATABASE_URL` is set, as it is
in GitHub Actions. Point it only at a throwaway database: the tests drop the
`applications` table.

## Host it

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection URL. Without it the API uses SQLite. |
| `API_KEY` | Long random secret that callers send in the `X-API-Key` header. |

Create a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and
store both values in the host's secret settings, never in Git. Start the service with:

```sh
python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

The API will not start with `DATABASE_URL` set and `API_KEY` missing. With a key set,
every route that reads or changes applications returns 401 without it; `/health` and
`/docs` stay open. In `/docs`, choose **Authorize** and paste the key.

## Understand the files

- `app/__init__.py`: marks the application package.
- `app/main.py`: request models, API key check, routes, and small persistence functions.
- `tests/test_api.py`: sends HTTP-like requests through FastAPI's test client.
- `requirements.txt`: exact versions from the tested environment.
- `.gitignore`: excludes personal records and generated environment files.

Trace: JSON request -> Pydantic validation -> route function -> parameterized
SQLite statement -> response model -> JSON response. A connection context
commits successful writes, rolls back errors, and always closes the connection.
The app factory lets each test choose its own database. Startup creates the table;
merely importing the module does not create a database file.

## Practice

1. Add two fictional applications using `/docs`, then filter by status.
2. Update one to `interview`. Explain why its company name stays unchanged.
3. Submit an empty company. Explain why the response is 422 and no row is saved.
4. Find the SQL `?` placeholders and explain why user input is passed separately.
5. Read `test_persistence_across_app_restarts` and explain what it proves.

## Deliberate limits

Single-user demo: one shared API key instead of user accounts, and no deletion,
pagination, frontend, or status history. Statuses can be changed freely, including
backwards; no hiring-process transition rules are imposed. Do not host this
app publicly without `API_KEY`, or enter real applicant information in demonstrations.
Later work should follow understanding of this version, not add technology for its
own sake. Development used AI assistance; personal mastery requires the exercises.

Sources: [FastAPI request bodies](https://fastapi.tiangolo.com/tutorial/body/)
and [testing](https://fastapi.tiangolo.com/tutorial/testing/).

## Run the sample

After installing the requirements, run `python demo.py` with your virtual environment active.
The script creates a fictional application, moves it to interview, then combines
company, status, and inclusive date filters to find November interviews. It prints
the matching count and the overall interview count. Expected output:

```text
November interviews at Example Ltd: 1
Application 1: interview
Interviews: 1
```
It calls the API in process and removes its temporary database when finished.

## Filter by application date

Use `GET /applications?applied_from=2026-02-01&applied_to=2026-02-28`
to list February applications. Both boundaries are inclusive and either can
be omitted. Date filters combine with company and status filters. Invalid dates
or a start date after the end date return 422.

## Check the running service

Request `GET /health` to check that the API can read its application table.
A healthy service returns HTTP 200 and `{"status":"ok"}`. A database failure
returns HTTP 503 with a "Database unavailable" message. This read-only check works with an empty database.

Swagger UI at `/docs` includes a valid fictional application example.
Expand `POST /applications`, choose **Try it out**, and execute the example
to create a record. Use the returned ID when looking it up or changing its status.

## License

[MIT](LICENSE)
