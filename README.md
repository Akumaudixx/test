# Nishinmoto AI

Nishinmoto AI is a warm, focused chat companion for untangling ideas,
working through problems, and finding clearer next steps. The browser UI is
plain HTML, CSS, and vanilla JavaScript; a small FastAPI server connects it to
Google Gemini.

## Run locally

Create a virtual environment and install the pinned backend dependencies:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

Configure the server environment (or copy `.env.example` as a reference):

```bash
export GEMINI_API_KEY="your-key"
export NISHINMOTO_MODEL="gemini-3.7-flash"
```

Start the single-process app server:

```bash
uvicorn server:app --host 127.0.0.1 --port 8000
```

Then open <http://localhost:8000>. **Settings** shows the active same-origin
endpoint and model. The API key stays on the server, is read only from
`GEMINI_API_KEY`, and is never sent to or stored in the browser. If the key is
not configured, the UI uses its offline demo replies.

## License

This project is available under the MIT License.
