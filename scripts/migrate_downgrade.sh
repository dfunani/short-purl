#!/bin/bash
#
# Run database migration downgrade inside the s2o-orchestrator-api container.
# Usage:
#   ./scripts/migrate_downgrade.sh          # downgrade one revision (-1)
#   ./scripts/migrate_downgrade.sh <rev>    # downgrade to a specific revision
#

set -e

CONTAINER="$(docker ps -q -f name=^s2o-orchestrator-api$)"

if [ -z "$CONTAINER" ]; then
    echo "Error: s2o-orchestrator-api container is not running."
    echo "Start it first with: ./scripts/start.sh (from local)"
    exit 1
fi

REVISION="${1:--1}"

echo "Running migrate_downgrade (revision: $REVISION) ..."

RUN_ID="$$-$(date +%s)-$RANDOM"
RESULT_FILE="/tmp/migrate_result_${RUN_ID}.json"
EXIT_FILE="/tmp/migrate_exit_${RUN_ID}.txt"

if ! docker exec -e MIGRATION_REVISION="$REVISION" -e MIGRATE_RESULT_FILE="$RESULT_FILE" -e MIGRATE_EXIT_FILE="$EXIT_FILE" "$CONTAINER" python -c "
import importlib, json, os
api = importlib.import_module('app.lambda.api')
result = api.migrate_downgrade({'revision': os.environ['MIGRATION_REVISION']})
open(os.environ['MIGRATE_RESULT_FILE'], 'w').write(result['body'])
open(os.environ['MIGRATE_EXIT_FILE'], 'w').write(str(0 if result['statusCode'] == 200 else 1))
"; then
    echo "Error: migrate_downgrade failed inside the container."
    exit 1
fi

EXIT_CODE=$(docker exec "$CONTAINER" cat "$EXIT_FILE")
BODY=$(docker exec "$CONTAINER" cat "$RESULT_FILE")
docker exec "$CONTAINER" rm -f "$RESULT_FILE" "$EXIT_FILE" >/dev/null 2>&1 || true
echo "$BODY" | python3 -c "
import sys, json
d = json.load(sys.stdin)
if d.get('summary'):
    print('Downgrade:', d['summary'])
    print()
print(json.dumps(d, indent=2))
"
exit "$EXIT_CODE"
