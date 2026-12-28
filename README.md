# QueryRelay

A Python 3.12 support API with local, deterministic answers. No model key is needed.

## Approach

POST /connect reads PostgreSQL metadata and constructs a graph of tables and keys. POST /chat matches words against live labels, follows short join paths, binds filters as parameters and formats returned values. Recent questions stay in memory per source and session. Rows are neither logged nor sent to an external model. Unsupported requests and query errors trigger a human handoff.

## Run

Install dependencies with `python -m pip install -r requirements.txt`. Run `uvicorn api:app --workers 1 --no-access-log`. Use one replica because source IDs and sessions are in memory. The Dockerfile accepts PORT. Public hosting needs HTTPS, outbound PostgreSQL access and continuous uptime. Use a restricted read-only database user with access only to customer-safe data.

## Practice\n\nOn the prepared Windows workspace, open Start-Web.cmd for the browser demo. The public UI accepts a source ID from /connect. Health checks use /health. GitHub Actions tests a disposable PostgreSQL schema on push.

Keep the supplied files outside Git. Set PRACTICE_URL privately to an empty development database with schema creation privileges. Run `python practice.py ../private` once. Start the API and run `python replay.py ../private`. For loopback PostgreSQL only, set ALLOW_LOCAL_DB=1 before starting the API. Public hosts require TLS.

Without PostgreSQL, run `python chat_local.py ../private` for SQLite practice or `python offline.py ../private` for all examples. Install httpx and run `python -m unittest` for synthetic schema and API tests.

## Limits

Rules depend on descriptive labels. Matching samples up to 600 label combinations per table. Complex policies, ambiguous joins and unfamiliar phrasing may yield incomplete answers. Handoff agreement alone does not measure factual accuracy. The public contract has no user authentication. Do not expose real private records.
