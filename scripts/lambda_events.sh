#!/bin/bash
# Run a Lambda-style event (e.g. seed_read_contracts_for_readvances) inside the offer-api container.
# Usage: ./scripts/lambda_events.sh -p PARTNER_UUID [-f LAMBDA_FUNCTION] [-h ENDPOINT_HOST]
#   -p  Partner UUID (required).
#   -f  Lambda function to call (default: app.lambda.contracts.seed_readvance_contracts_for_partner).
#   -h  LocalStack/endpoint host; sets AWS_ENDPOINT_URL=http://HOST:4566
# Example: ./scripts/lambda_events.sh -p 00000000-6ec0-47a1-8572-e80ba4fb9124 -h localhost

set -e
DEFAULT_PARTNER_ID="00000000-6ec0-47a1-8572-e80ba4fb9124"
DEFAULT_LAMBDA_FUNCTION="app.api.events.ocr.ocr_event_handler"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PARTNER_ID="${PARTNER_ID:-$DEFAULT_PARTNER_ID}"
LAMBDA_FUNCTION="${LAMBDA_FUNCTION:-$DEFAULT_LAMBDA_FUNCTION}"
# Default to env; -h overrides
AWS_ENDPOINT_URL="${AWS_ENDPOINT_URL:-}"

usage() {
  echo "Usage: $0 -p PARTNER_UUID [-f LAMBDA_FUNCTION] [-h ENDPOINT_HOST]"
  echo "  -p  Partner UUID (required)."
  echo "  -f  Lambda function (default: $DEFAULT_LAMBDA_FUNCTION)."
  echo "  -h  Endpoint host for LocalStack; sets AWS_ENDPOINT_URL=http://HOST:4566"
  exit 1
}

while getopts "p:f:h:" opt; do
  case "$opt" in
    p) PARTNER_ID="$OPTARG" ;;
    f) LAMBDA_FUNCTION="$OPTARG" ;;
    h) AWS_ENDPOINT_URL="http://${OPTARG}:4566" ;;
    *) usage ;;
  esac
done

if [ -z "$PARTNER_ID" ] || [ -z "$LAMBDA_FUNCTION" ]; then
  usage
else
  echo "Using partner ID: $PARTNER_ID"
  echo "Using lambda function: $LAMBDA_FUNCTION"
fi


if [ -n "$AWS_ENDPOINT_URL" ]; then
  echo "Using endpoint: $AWS_ENDPOINT_URL"
else
  echo "No AWS_ENDPOINT_URL set (container will use its own env)"
fi

cd "$REPO_ROOT"

# Pass AWS_ENDPOINT_URL into the container when set
EXEC_ENV=()
if [ -n "$AWS_ENDPOINT_URL" ]; then
  EXEC_ENV=(-e "AWS_ENDPOINT_URL=$AWS_ENDPOINT_URL")
fi

docker compose exec "${EXEC_ENV[@]}" faas-spike-api python -c "
from app import lambda_handler

event = {
    'event_type': 'invoke',
    'invoke_function': '$LAMBDA_FUNCTION',
    'params': {
        'document_id': '52667c0d-f138-4d42-af05-dd045f758114',
        's3_key': 'assets/FNB 2.pdf',
        'password': None
    }
}
context = {}
result = lambda_handler(event, context)
print('Result:', result)
"

echo "Done."