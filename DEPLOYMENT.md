# Run S-CARD

Run these commands from the root of this checkout on `main`. The website serves the browser-based SMS checker, the public example search, and recorded results on one port. The default stack runs independently. You can add neural retrieval or run the offline Spark jobs separately.

| Configuration | Services and evidence |
| --- | --- |
| Default | Nginx serves the website. FastAPI builds a read-only SQLite database in memory from the versioned public files, ranks the masked training excerpts with BM25 and topic aliases, and returns exact quotations. |
| Optional neural stack | PostgreSQL/pgvector stores the public release and Nomic vectors. Ollama serves embeddings and the local language model. The website reports the retrieval and quotation-selection method actually used. |
| Optional Spark cluster | A separate master and two workers run the offline lakehouse and model jobs. The website can show recorded evidence while the cluster is stopped. |

## Start the website

```sh
docker compose config --quiet
docker compose up -d --build --wait
python3 scripts/check_running_app.py
```

Open <http://localhost:8680>. For a remote deployment, open the HTTPS address configured for its frontend. The default bind address is `0.0.0.0` on port 8680. Set `FRONTEND_BIND=127.0.0.1` for local-only access or change `FRONTEND_PORT`. Only Nginx publishes a host port in the website configuration. The optional neural setup retains the historical Compose project name `scard-sprint2` so existing named model and database volumes can be reused.

A fresh build needs access to Docker images and Python packages. After building, `docker compose up -d --no-build` reuses the local website images. The public search uses the bundled export without any runtime network download. Use `docker compose down` to stop the website.

### Present on a laptop or phone

For a laptop presentation, run the launcher from the same project folder:

```sh
bash scripts/showcase.sh
```

The launcher rebuilds the website and API together under Compose project `scard-showcase5`, binds port 8695 on loopback, then checks the public release and signs in to the presenter room to verify access and logout.

**Set or change the team password on the laptop** with one command:

```sh
bash scripts/showcase.sh --set-password
```

Type the chosen password twice at the hidden prompts. The launcher saves it in a private host file, recreates the services, and closes previous presenter sessions. If a build is interrupted, rerun `bash scripts/showcase.sh` to finish with the saved value. The password may contain 7–256 characters.

An explicitly chosen password takes priority on future launcher runs. Without one, the launcher uses `SCARD_PRESENTER_PASSWORD` from the shell if set, or creates a random password for that host. Both private files live under `${XDG_CONFIG_HOME:-$HOME/.config}/scard-showcase/`, outside the checkout. Use `bash scripts/showcase.sh --password` in a private terminal to read the configured value.

Open [the visitor experience](http://127.0.0.1:8695/#presentation) on the laptop. If your existing Cloudflare tunnel forwards to this project’s frontend, keep its public HTTPS address. To start a new temporary tunnel, run `bash scripts/showcase.sh --share` and copy the HTTPS URL printed by Cloudflare. Guests can append `/#presentation`. On a teammate’s phone, choose **Presentation → Presenter notes**, or bookmark the same URL with `/#presentation/team/evidence/spark` to open the Spark results after sign-in. Control-C in the tunnel terminal ends that tunnel. `bash scripts/showcase.sh --stop` stops this project's website.

### Use your own presenter notes

A fresh checkout includes [example presenter notes](backend/app/presenter_example.json). The website requires sign-in to view the notes through the app, and the example itself is public. The team's original private speaking notes are excluded from this release.

To prepare private notes, start with the example below. Run this once, then edit the copy. The `-n` flag preserves any notes already at that path.

```sh
mkdir -p data/private
cp -n backend/app/presenter_example.json data/private/presenter_notes.json
export SCARD_PRESENTER_NOTES_FILE=./data/private/presenter_notes.json
bash scripts/showcase.sh
```

For a Python launch, export the same path and a `SCARD_PRESENTER_PASSWORD` before starting the server. It opens the selected file when an authenticated client requests the notes. With plain Docker Compose, set that variable and `SCARD_PRESENTER_PASSWORD` in the launching shell, then run `docker compose up -d --force-recreate backend`. The file is mounted read-only. Keep it in the ignored `data/private/` directory. For updated notes, restart the Python server or recreate the backend container.

Presenter sessions last one hour and close on sign-out or backend restart. Repeated incorrect guesses trigger a shared attempt limit. Deployments without a valid password leave the presenter room closed. Use HTTPS for sign-in from a phone, or localhost on the laptop. Multiple backend processes would need a shared session and rate-limit store.

## Run with Python instead

On a host with Python 3.12, install the application dependencies once, then run the same FastAPI routes and static files in one process:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/serve_showcase.py
```

Open <http://127.0.0.1:8680>. Run `python3 scripts/check_running_app.py` from another terminal. For Windows, the virtual-environment interpreter is `.venv\Scripts\python.exe`. The development server defaults to loopback. Its `--port` option changes the port.

## Enable vector retrieval and the language model

The bundled path works throughout model setup. The neural stack uses extra memory, model storage and registry access, or cached weights. For existing installations, preserve the current database name, user and password. On a fresh host, copy `.env.example` to `.env` if needed and supply a local `DB_PASSWORD`. Use the existing password for a retained database volume. Changing an environment variable cannot rotate the stored password.

On macOS/Linux, the following variable applies the neural overlay to subsequent Compose commands in the same shell. Alternatively pass `-f docker-compose.yml -f docker-compose.neural.yml` on each command.

```sh
export COMPOSE_FILE=docker-compose.yml:docker-compose.neural.yml
docker compose config --quiet
docker compose up -d --build postgres ollama backend frontend
docker compose up -d --build model-pull index
docker compose logs -f index
```

The pull job checks for each model locally and downloads only missing weights into the named model volume. The default models are `nomic-embed-text` and `llama3.2:3b`. The index job applies the public SQL schema, validates the masked training export, loads eligible text and builds matching 768-dimensional vectors. The API and index worker serialize concurrent imports of the same release. Existing database contents must pass release checks. Re-running the index reuses vectors whose release and text hash match. To explicitly rerun failed setup:

```sh
docker compose run --rm model-pull
docker compose run --rm --no-deps index
docker compose exec -T ollama ollama list
curl -fsS http://localhost:8680/api/explorer/status
python3 scripts/check_running_app.py --require-neural
```

Open **Public examples**, expand **Search settings**, and select **Ask the language model (RAG)**. The model selects eligible source excerpts. The server assembles each displayed quotation from its source. The base installation allows eight seconds for model selection and 2.5 seconds for a query embedding. The neural overlay allows 30 and eight seconds respectively to accommodate cold CPU starts. The recorded CPU trial timed out at eight seconds, then selected sources in 12.943 seconds on a retry with the longer limit. Set `SCARD_LLM_TIMEOUT_SECONDS` (up to 30) or `SCARD_EMBED_TIMEOUT_SECONDS` (up to 10) and recreate the backend to adjust those budgets. The neural smoke check requires both a pgvector result and a selection from Ollama. The standard smoke check accepts the labeled bundled mode.

If you already run Ollama natively and only want model-assisted selection, set `OLLAMA_BASE_URL` to the reachable service URL and start the default website. In Compose on a typical desktop this is `http://host.docker.internal:11434`. The Python-only launcher can use `http://127.0.0.1:11434`. Pull `llama3.2:3b` on that host. Public search continues to use the bundled index in this configuration.

## Diagnose the running site

| Check | Interpretation |
| --- | --- |
| `/frontend-health` | The web server is accepting requests. |
| `/api/health` | FastAPI is responding. |
| `/api/ready` | The public SQL release is readable and the masked training index has passed its file and lineage checks. `database` identifies PostgreSQL (`connected`) or `bundled-sqlite`. |
| `/api/explorer/status` | Describes the public training corpus and optional model/vector services. |
| `python3 scripts/check_running_app.py` | Requests JavaScript modules and the frozen classifier, runs four SQL queries, requires distinct ringtone evidence, and checks abstention with missing or insufficient context. |
| `python3 scripts/check_running_app.py --require-neural` | Requires the optional infrastructure to produce a live vector result and model-selected evidence. |

If the neural index is empty, a query can still return bundled lexical matches. This path uses topic aliases and has different rankings from learned vectors. A topic with no supported match can return an empty result. The message text entered into the private checker never belongs in a public research query.

If a model download stops, inspect `docker compose logs --tail=80 model-pull index`, confirm registry connectivity/disk space, and rerun the two one-shot jobs. The app can continue serving excerpts while the model is unavailable. If PostgreSQL credentials or a retained schema do not match the release, inspect `docker compose logs --tail=80 backend postgres` and `/api/ready`. The API can serve the verified local release while it retries initialization. Back up a retained database before any migration. Normal stops and restarts preserve database and model volumes.

The first private check needs the browser model and JavaScript modules to load. A failed JavaScript MIME check usually indicates the wrong static server or a stale Nginx image. Rebuild the website services, hard-refresh, and rerun the smoke check. When the API is down the already-loaded private checker still operates in the tab.

## Run the Sprint 4 Spark experiment

Use the Spark overlay included in this checkout. It builds the same Python dependencies, including NumPy, on the driver and both executors. Start it separately from the live website:

```sh
export COMPOSE_FILE=docker-compose.yml:docker-compose.spark.yml
docker compose --profile spark up -d --build --wait spark-master spark-worker-1 spark-worker-2
docker compose exec -T spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 --conf spark.driver.host=spark-master \
  --conf spark.driver.bindAddress=0.0.0.0 --conf spark.executor.cores=1 --conf spark.cores.max=2 \
  /scard/processing/spark_lakehouse.py
```

A one-shot initializer grants the Spark group write access on the two output directories, without modifying existing evidence files. To update the website after a new run, execute `python3 processing/export_spark_results.py evidence/sprint4/<run_id>/run_summary.json evidence/sprint4/20261115T023204Z/run_summary.json frontend/public/spark-results.json` with the actual run ID, then rebuild the frontend.

The Spark master UI is available on the host at <http://127.0.0.1:18080>. The job UI at <http://127.0.0.1:14040> is active during a job. Successful runs write Parquet to `data/lake/<run_id>/` and evaluation output to `evidence/sprint4/<run_id>/`. The UI shows a recorded experiment and identifies the run. Inspect its run ID before comparing it with a new cluster execution.

## Stop the services

Use `docker compose down` with the same `COMPOSE_FILE` and profiles used at launch. For the Spark cluster use `docker compose --profile spark down`. Clear `COMPOSE_FILE` with `unset COMPOSE_FILE` when returning to the default showcase. Stop/start retains volumes. For a shared host, configure HTTPS and persistent storage for any enabled PostgreSQL and Ollama services. The [showcase evaluation](docs/sprint5/SHOWCASE.md) describes the environments used for the recorded tests.
