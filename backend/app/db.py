import os


def connect():
    import psycopg
    from psycopg.rows import dict_row

    # Parameters avoid URL escaping problems with special characters in passwords.
    url = os.getenv("DATABASE_URL")
    if url:
        return psycopg.connect(url, row_factory=dict_row, connect_timeout=5, prepare_threshold=None)
    return psycopg.connect(host=os.getenv("DB_HOST", "postgres"),
        port=int(os.getenv("DB_PORT", "5432")), dbname=os.getenv("DB_NAME", "scard"),
        user=os.getenv("DB_USER", "scard"), password=os.environ["DB_PASSWORD"],
        sslmode=os.getenv("DB_SSLMODE", "prefer"), row_factory=dict_row, connect_timeout=5, prepare_threshold=None)
