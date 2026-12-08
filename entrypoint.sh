#!/bin/sh
echo "Running database migration..."
alembic -c migrations/alembic.ini upgrade head
echo "Database migration completed."

echo "Starting FastAPI application..."
uvicorn app:app --host 0.0.0.0 --port 8000 --reload

tail -f /dev/null