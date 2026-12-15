"""Local MDLP stand. Uvicorn receives keyed 701s. The CLI delivers a chosen receipt."""

import argparse
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException

from app.marking.schemas import Acceptance, ReceiptAnswer

app = FastAPI(title="Имитатор МДЛП")


@contextmanager
def database():
    with (
        closing(
            sqlite3.connect(
                os.environ.get("MDLP_SIMULATOR_DB", ".mdlp-simulator.sqlite3")
            )
        ) as db,
        db,
    ):
        db.execute(
            "CREATE TABLE IF NOT EXISTS attempts (key TEXT PRIMARY KEY, payload TEXT NOT NULL, answer TEXT)"
        )
        yield db


@app.get("/701/{key}")
def lookup(key: UUID) -> Acceptance:
    with database() as db:
        row = db.execute(
            "SELECT payload FROM attempts WHERE key=?", (str(key),)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Попытка не зарегистрирована.")
    return Acceptance.model_validate_json(row[0])


@app.put("/701/{key}")
def register(key: UUID, payload: Acceptance) -> Acceptance:
    if key != payload.attempt_key:
        raise HTTPException(409, "Ключ запроса отличается от ключа сообщения.")
    with database() as db:
        db.execute(
            "INSERT INTO attempts(key,payload) VALUES(?,?) ON CONFLICT(key) DO NOTHING",
            (str(key), payload.model_dump_json()),
        )
        row = db.execute(
            "SELECT payload FROM attempts WHERE key=?", (str(key),)
        ).fetchone()
        if Acceptance.model_validate_json(row[0]) != payload:
            raise HTTPException(409, "Состав попытки уже зафиксирован.")
    return payload


def decide(key: UUID, result: str, reason: str | None) -> ReceiptAnswer:
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT payload,answer FROM attempts WHERE key=?", (str(key),)
        ).fetchone()
        if row is None:
            raise ValueError("У имитатора нет отправки с этим ключом.")
        if row[1]:
            answer = ReceiptAnswer.model_validate_json(row[1])
            if (answer.result, answer.reason) != (result, reason):
                raise ValueError("По этой попытке уже выдана другая квитанция.")
            return answer
        payload = Acceptance.model_validate_json(row[0])
        answer = ReceiptAnswer(
            attempt_key=key,
            result=result,
            answered_at=datetime.now(UTC),
            reason=reason,
            sgtins=payload.sgtins,
        )
        db.execute(
            "UPDATE attempts SET answer=? WHERE key=?",
            (answer.model_dump_json(), str(key)),
        )
        return answer


def main():
    parser = argparse.ArgumentParser(
        description="Доставить квитанцию локального имитатора МДЛП"
    )
    parser.add_argument("result", choices=["confirmed", "rejected"])
    parser.add_argument("attempt_key", type=UUID)
    parser.add_argument("--reason")
    parser.add_argument(
        "--api", default=os.environ.get("WAREHOUSE_API_URL", "http://127.0.0.1:8000")
    )
    args = parser.parse_args()
    key = os.environ.get("MDLP_API_KEY")
    if not key:
        parser.error("Требуется MDLP_API_KEY.")
    try:
        answer = decide(args.attempt_key, args.result, args.reason)
        response = httpx.post(
            args.api.rstrip("/") + "/api/v1/integrations/mdlp/receipts",
            headers={"X-MDLP-Key": key},
            json=answer.model_dump(mode="json"),
            timeout=5,
        )
        response.raise_for_status()
    except (ValueError, httpx.HTTPError) as exc:
        parser.exit(1, f"{exc}\n")
    print(response.text)


if __name__ == "__main__":
    main()
