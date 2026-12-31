import json
import os
from contextlib import contextmanager

import pymysql
from celery import Celery
from redis import Redis

password = os.environ["VF_PASS"]
url = f"redis://:{password}@127.0.0.1:16399/0"
redis = Redis.from_url(url, socket_connect_timeout=4)
celery = Celery("videofactory", broker=url)
celery.conf.update(
    task_default_queue="vf",
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_ignore_result=True,
    broker_transport_options={"visibility_timeout": 3600},
    broker_connection_retry_on_startup=True,
)


@contextmanager
def db():
    with pymysql.connect(
        host="127.0.0.1",
        user="vf",
        password=password,
        port=13326,
        database="videofactory",
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cur:
            yield cur


def init():
    redis.ping()
    with db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS jobs(id VARCHAR(64) PRIMARY KEY, report JSON NOT NULL, modified TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS assets(id CHAR(64) PRIMARY KEY, info JSON NOT NULL)"
        )

    from production import OUT

    with db() as c:
        for path in OUT.glob("*/report.json"):
            row = json.loads(path.read_text(encoding="utf8"))
            c.execute(
                "INSERT IGNORE INTO jobs(id,report) VALUES (%s,%s)",
                (row["id"], json.dumps(row)),
            )


def put(row):
    with db() as c:
        c.execute(
            "INSERT INTO jobs(id,report) VALUES (%s,%s) ON DUPLICATE KEY UPDATE report=VALUES(report)",
            (row["id"], json.dumps(row)),
        )


def jobs():
    with db() as c:
        c.execute("SELECT report FROM jobs ORDER BY modified DESC,id DESC LIMIT 500")
        return [json.loads(r[0]) for r in c.fetchall()]


def queue(folder):
    from fastapi import HTTPException

    import main

    name = folder.name
    if not redis.set("pending:" + name, 1, nx=True, ex=86400):
        raise HTTPException(409, "已在队列中")
    report = main.read(folder / "report.json")
    report.update(status="queued", stage="等待 Celery")
    try:
        put(report)
        produce.apply_async(args=[name], retry=False)
    except Exception:
        redis.delete("pending:" + name)
        report.update(status="failed", stage="提交失败")
        put(report)
        raise


@celery.task(name="vf.produce")
def produce(name):
    import main

    folder = main.locate(name)
    with redis.lock("work:" + name, timeout=3600, blocking_timeout=1):
        try:
            if main.read(folder / "report.json")["status"] != "done":
                main.work(folder)
            else:
                put(main.read(folder / "report.json"))
        finally:
            redis.delete("pending:" + name)


@celery.task(name="vf.scan")
def scan():
    from library import index

    try:
        index()
        redis.set("scan_state", "已完成")
    except Exception as exc:
        redis.set("scan_state", str(exc)[:250])
        raise
    finally:
        redis.delete("scanning")
