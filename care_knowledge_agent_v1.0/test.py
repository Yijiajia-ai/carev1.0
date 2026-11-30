from dotenv import load_dotenv
import os
import psycopg2
from pymilvus import connections, utility

load_dotenv()

def test_postgres():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST"),
        port=os.getenv("POSTGRES_PORT"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        dbname=os.getenv("POSTGRES_DB")
    )
    cur = conn.cursor()
    cur.execute("SELECT version();")
    print("[OK] PostgreSQL 连接成功，版本:", cur.fetchone()[0][:50] + "...")
    conn.close()

def test_milvus():
    connections.connect(alias="default", host=os.getenv("MILVUS_HOST"), port=os.getenv("MILVUS_PORT"))
    print("[OK] Milvus 连接成功，现有集合:", utility.list_collections())
    connections.disconnect("default")

if __name__ == "__main__":
    test_postgres()
    test_milvus()