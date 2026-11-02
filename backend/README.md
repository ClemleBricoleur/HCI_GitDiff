# FastAPI backend

Small server on top of Joshua's `extraction_json.py`. It calls `extract_diff()` on a
local repo and sends the JSON to the frontend or the extension. The extractor and its
JSON format are not changed.

## Run

Needs Python 3.11+ and git. Run from the repo root (where `extraction_json.py` is).
`py --list` shows your Python versions, change `-3.12` if you have another one:

```powershell
py -3.12 -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install --no-cache-dir -r backend/requirements.txt
.\backend\.venv\Scripts\python.exe -m uvicorn backend.app:app --port 8000
```

`--no-cache-dir` is there because pip got stuck writing its cache on my machine.
On Mac/Linux use `python3 -m venv backend/.venv` and `backend/.venv/bin/python`.

- <http://127.0.0.1:8000/docs>: all the endpoints, you can try them from the browser
- <http://127.0.0.1:8000/demo>: small test page for `/api/diff`

## Endpoints

| Endpoint | Returns |
| --- | --- |
| `GET /health` | `{"status": "ok", "schema_version": "1.0"}`, doesn't check the repo |
| `GET /api/diff` | exactly what `extract_diff()` returns, no wrapper |
| `GET /api/files` | same, but each file has `hunk_ids` instead of `hunks`. For a file list. |
| `GET /api/files/{path}` | one file with its hunks, ids stay the same as in `/api/diff` |
| `GET /api/hunks/{id}` | one hunk with its lines: `file`, `hunk`, `previous_id`, `next_id`, `total_hunks` |
| `WS /ws/diff` | the diff on connect, then again each time it changes |

All of them except `/health` take these params:

| Param | Default | |
| --- | --- | --- |
| `mode` | `unstaged` | `unstaged`, `staged` or `compare` |
| `base`, `head` | | commit or branch, required for `compare` and rejected otherwise |
| `include_content` | `true` | `false` leaves out the `lines` of each hunk. Not on `/api/files` and `/api/hunks`. |

For previous/next, call `/api/hunks/{id}` with the `previous_id` or `next_id` from the last
response. They are `null` at the first and last hunk. Hunks go across files, in the same
order as the JSON.

`unstaged` and `staged` are the same as `git diff` and `git diff --staged`, so a new
file only shows up after it is staged. The server never stages or changes anything.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/diff?mode=compare&base=HEAD~1&head=HEAD' |
    ConvertTo-Json -Depth 20
```

```javascript
const res = await fetch("http://127.0.0.1:8000/api/diff?mode=compare&base=main&head=HEAD");
const data = await res.json();
if (!res.ok) throw new Error(JSON.stringify(data.detail));
for (const file of data.files) console.log(file.path, file.hunks.length);
```

## WebSocket

`/ws/diff` is for keeping a display up to date without asking again. It takes the same
params as `/api/diff`. The server checks git every 2 seconds and only sends when something
changed. Send it any text to make it check right away.

```javascript
const socket = new WebSocket("ws://127.0.0.1:8000/ws/diff?include_content=false");
socket.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "diff") console.log(message.data.summary);
  else console.error(message.detail);  // type "error", it keeps checking after this
};
```

Bad params or an origin that isn't in `HCI_CORS_ORIGINS` are refused during the handshake
(HTTP 403). Programs that send no `Origin` header (not a browser) are allowed.

## Use with HunkBrowser

Clément's `HunkBrowser` (branch `dev/cb`) reads a JSON file, so save the response first:

```powershell
Invoke-WebRequest 'http://127.0.0.1:8000/api/diff?mode=compare&base=HEAD~1&head=HEAD' -OutFile diff.json
dotnet run --project HunkBrowser -- diff.json
```

## JSON format

The full format is at the top of `extraction_json.py`. A few things to watch:

- Hunk ids are only valid for the current diff. They shift if the working tree changes.
- `total_lines` can be `null` (binary files, pure renames), check it before scaling.
- With `include_content=false` the `lines` key is missing, not an empty list.

## Config

Set these before starting the server:

| Variable | Meaning | Default |
| --- | --- | --- |
| `HCI_REPO_PATH` | repo to read | this repo |
| `HCI_CORS_ORIGINS` | allowed browser origins, comma separated | ports 3000 and 5173 on `localhost` and `127.0.0.1` |

The repo is set on the server only. A request can't pick another path.

## Errors

| Status | When |
| --- | --- |
| 404 | the file or hunk is not in this diff |
| 422 | bad params, or `base`/`head` is not a commit |
| 503 | git failed or the repo path is wrong (details go to the server log) |

The message is in the `detail` field.

## Tests

```powershell
.\backend\.venv\Scripts\python.exe -m pip install --no-cache-dir -r backend/requirements-test.txt
.\backend\.venv\Scripts\python.exe -m unittest backend.tests.test_app
.\backend\.venv\Scripts\python.exe -m unittest test_extraction_json
```
