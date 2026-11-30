"""Verify pgvector, Ollama model availability and Spark worker registration."""
import json
import subprocess
import sys


def compose(*args):
    return subprocess.run(
        ["docker", "compose", *args], check=True, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout.strip()


def main():
    # PostgreSQL extension is installed in the active database.
    extension = compose(
        "exec", "-T", "postgres", "sh", "-lc",
        "psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" -Atc \"SELECT extversion FROM pg_extension WHERE extname = 'vector';\"",
    )
    if not extension:
        raise RuntimeError("pgvector extension is missing")
    print(f"PASS: pgvector {extension}")

    # The model pull job should have completed and at least one model is listed.
    models = compose("exec", "-T", "ollama", "ollama", "list")
    model_lines = [line for line in models.splitlines() if line.strip()]
    if len(model_lines) < 2:
        raise RuntimeError("Ollama has no pulled model; inspect model-pull logs")
    print("PASS: Ollama model inventory is non-empty")

    # Query Spark's master JSON endpoint from inside the private network.
    spark_json = compose(
        "exec", "-T", "spark-master", "python3", "-c",
        "import urllib.request; print(urllib.request.urlopen('http://localhost:8080/json/', timeout=5).read().decode())",
    )
    payload = json.loads(spark_json)
    workers = [w for w in payload.get("workers", []) if w.get("state") == "ALIVE"]
    if len(workers) < 2:
        raise RuntimeError(f"Expected at least two ALIVE Spark workers; found {len(workers)}")
    print(f"PASS: Spark master has {len(workers)} ALIVE workers")


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
