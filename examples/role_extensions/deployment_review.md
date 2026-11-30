# Dash deployment review example

Use the complete runnable team repository at its root. The uploaded role packet is a merge package, not a standalone application. Record actual results; do not mark checks passed before running them.

1. `docker compose config --quiet` parses without exposing secrets.
2. `docker compose up --build -d` starts the application, pgvector PostgreSQL, Ollama/model-pull, Spark master and two workers.
3. `docker compose ps` shows all long-running services healthy and `model-pull` exited successfully.
4. `python scripts/check_running_app.py` confirms the frontend proxy, backend and 5,159 public messages.
5. `python scripts/check_infrastructure.py` confirms pgvector, the configured Ollama model and two registered Spark workers.
6. Only frontend has a published host port. Backend, PostgreSQL, Ollama and Spark remain private.
7. `docker compose down` followed by `docker compose up -d` retains PostgreSQL rows and Ollama model weights.
8. Review `DEPLOYMENT.md` for service versions, readiness, recovery, scaling, governance and instructor-managed k3s boundaries.

Add date, host OS/architecture, Docker Engine/Compose versions, image tags/digests, results and actual commit link to the deployment record after personally performing the checks. Docker was unavailable in the build environment, so local runtime verification is still required.
