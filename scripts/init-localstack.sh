#!/bin/bash


# ============================================================================
# Set environment variables
# ============================================================================

export AWS_ENDPOINT_URL=http://localhost:4566
echo "Checking LocalStack health..."
MAX_RETRIES=5
RETRY_COUNT=0
HEALTH_CHECK_URL="http://localhost:4566/_localstack/health"
BUCKET_NAME=${S3_BUCKET_NAME:-url-shortener-local-url-shortener}
REGION=${AWS_DEFAULT_REGION:-us-east-1}
LAMBDA_FUNCTION_NAME=${LAMBDA_FUNCTION_NAME:-url-shortener-local}
LAMBDA_ROLE="arn:aws:iam::000000000000:role/lambda-role"
LAMBDA_PACKAGE_PATH="/tmp/lambda-package/lambda-package.zip"
LAMBDA_PACKAGE_DIR="/tmp/lambda-package"
# Match Lambda runtime arch to the container so native wheels from uv sync work.
CONTAINER_ARCH="$(uname -m)"
case "$CONTAINER_ARCH" in
  aarch64|arm64)
    LAMBDA_ARCH=${LAMBDA_ARCH:-arm64}
    ;;
  x86_64|amd64)
    LAMBDA_ARCH=${LAMBDA_ARCH:-x86_64}
    ;;
  *)
    LAMBDA_ARCH=${LAMBDA_ARCH:-x86_64}
    ;;
esac

# ============================================================================
# Run LocalStack health check
# ============================================================================

while [ $RETRY_COUNT -lt $MAX_RETRIES ]; do
  if curl -f "$HEALTH_CHECK_URL" >/dev/null 2>&1; then
    echo "LocalStack is ready!"
    break
  else
    RETRY_COUNT=$((RETRY_COUNT + 1))
    if [ $RETRY_COUNT -lt $MAX_RETRIES ]; then
      echo "Waiting for LocalStack to become healthy... (attempt $RETRY_COUNT/$MAX_RETRIES)"
      sleep 2
    else
      echo "ERROR: LocalStack health check failed after $MAX_RETRIES attempts."
      echo "LocalStack is not running or not healthy at $HEALTH_CHECK_URL"
      exit 1
    fi
  fi
done

# ============================================================================
# Create S3 bucket
# ============================================================================


echo "Creating S3 bucket: $BUCKET_NAME in region: $REGION"

# Use awslocal to create bucket (idempotent - will skip if exists)
awslocal s3 mb s3://$BUCKET_NAME --region $REGION 2>&1 || {
  # Check if bucket already exists
  if awslocal s3 ls s3://$BUCKET_NAME 2>&1 | grep -q "NoSuchBucket"; then
    echo "Bucket creation failed"
    exit 1
  else
    echo "Bucket already exists or was created successfully"
  fi
}

echo "S3 bucket '$BUCKET_NAME' is ready!"

# ============================================================================
# Create Main Lambda function
# ============================================================================


echo "Creating Lambda function: $LAMBDA_FUNCTION_NAME"

# Clear lambda-package directory on every startup to ensure fresh packaging
echo "Clearing previous Lambda package..."
rm -rf "$LAMBDA_PACKAGE_DIR"/*
rm -f "$LAMBDA_PACKAGE_PATH"

# Source location: the shared local stack mounts this service at its own
# path (/tmp/source belongs to another service there); the standalone compose
# uses /tmp/source.
if [ -d "/tmp/url-shortener-source/app" ]; then
  LAMBDA_SOURCE="/tmp/url-shortener-source"
else
  LAMBDA_SOURCE="/tmp/source"
fi
echo "Using Lambda source: $LAMBDA_SOURCE"

# Check if source code is available
if [ ! -d "$LAMBDA_SOURCE/app" ]; then
  echo "ERROR: App source code not found at $LAMBDA_SOURCE/app"
  echo "Skipping Lambda function creation"
  LAMBDA_PACKAGE_PATH=""
else
  echo "Packaging Lambda function with app code..."
  mkdir -p "$LAMBDA_PACKAGE_DIR"
  cd "$LAMBDA_PACKAGE_DIR"
  
  # Copy application code
  echo "Copying application code..."
  cp -r "$LAMBDA_SOURCE/app" .

  # Create Lambda handler wrapper that imports app.lambda_handler
  cat > lambda_handler.py << 'LAMBDA_EOF'
"""Lambda handler wrapper that imports app.lambda_handler."""
import os
import sys

# Add package directory to path
sys.path.insert(0, os.path.dirname(__file__))

# Set environment to avoid app initialization issues during testing
os.environ.setdefault("TESTING", "false")

# Import the app's lambda_handler
from app import lambda_handler

# Export handler (AWS Lambda expects handler function)
def handler(event, context):
    """AWS Lambda handler entry point that calls app.lambda_handler."""
    return lambda_handler(event, context)
LAMBDA_EOF
  
  echo "Installing dependencies with uv..."
  if [ ! -f "$LAMBDA_SOURCE/pyproject.toml" ] || [ ! -f "$LAMBDA_SOURCE/uv.lock" ]; then
    echo "ERROR: pyproject.toml and uv.lock must be mounted at $LAMBDA_SOURCE"
    LAMBDA_PACKAGE_PATH=""
  else
    if ! command -v uv >/dev/null 2>&1; then
      echo "Installing uv..."
      curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
    fi

    export TMPDIR="$LAMBDA_PACKAGE_DIR/tmp"
    mkdir -p "$TMPDIR"

    LAMBDA_VENV="$LAMBDA_PACKAGE_DIR/.venv"
    echo "Installing runtime dependencies from uv.lock (Lambda arch: $LAMBDA_ARCH)..."
    # LocalStack's own venv must not override the lambda package venv path.
    unset VIRTUAL_ENV VIRTUAL_ENV_PROMPT
    if ! UV_PROJECT_ENVIRONMENT="$LAMBDA_VENV" uv sync \
      --frozen \
      --no-dev \
      --no-install-project \
      --directory "$LAMBDA_SOURCE" \
      --python 3.13 \
      --no-cache \
      2>&1 | tee /tmp/uv-install.log; then
      echo "ERROR: uv sync failed"
      tail -20 /tmp/uv-install.log || true
      LAMBDA_PACKAGE_PATH=""
    else
      SITE_PACKAGES="$(find "$LAMBDA_VENV/lib" -type d -name site-packages | head -1)"
      if [ -z "$SITE_PACKAGES" ] || [ ! -d "$SITE_PACKAGES/mangum" ]; then
        echo "ERROR: mangum was not installed from uv.lock"
        LAMBDA_PACKAGE_PATH=""
      else
        cp -a "$SITE_PACKAGES/." "$LAMBDA_PACKAGE_DIR/"
      fi
    fi

    rm -rf "$TMPDIR" "$LAMBDA_VENV" /tmp/uv-install.log 2>/dev/null || true
  fi

  if [ -z "$LAMBDA_PACKAGE_PATH" ]; then
    echo "Skipping Lambda package creation"
  else
  # Initialize variables for S3 usage
  USE_S3=false
  S3_KEY=""
  
  # Create zip file
  echo "Creating Lambda deployment package..."
  if ! command -v zip &> /dev/null; then
    echo "ERROR: zip command not found in container"
    echo "Skipping Lambda package creation"
    LAMBDA_PACKAGE_PATH=""
  else
    cd "$LAMBDA_PACKAGE_DIR"
    ZIP_LOG="/tmp/lambda-package-zip.log"
    zip -r "$LAMBDA_PACKAGE_PATH" . \
      -q \
      -x "*.pyc" \
      -x "*.pyo" \
      -x "__pycache__/*" \
      -x "*/__pycache__/*" \
      -x "tmp/*" \
      -x "*.dist-info/INSTALLER" \
      -x "*.dist-info/LICENSE*" \
      -x "*.dist-info/RECORD" \
      -x "*.dist-info/REQUESTED" \
      -x "*.dist-info/WHEEL" \
      -x "*.egg-info/*.txt" \
      -x "*.md" \
      -x "requirements*.txt" \
      -x "*.rst" \
      -x "LICENSE*" \
      -x "CHANGELOG*" \
      -x "README*" \
      -x "tests/*" \
      -x "test/*" \
      -x "*/tests/*" \
      -x "*/test/*" \
      -x "*.test.*" \
      -x "mypy/*" \
      -x "ruff/*" \
      -x ".mypy_cache/*" \
      -x ".ruff_cache/*" \
      -x ".pytest_cache/*" \
      -x ".venv/*" \
      -x "*.pyi" \
      -x "*.typed" \
      > "$ZIP_LOG" 2>&1
    ZIP_EXIT=$?
    grep -v "WARNING:" "$ZIP_LOG" || true
    if [ "$ZIP_EXIT" -ne 0 ]; then
      echo "ERROR: Failed to create zip file"
      LAMBDA_PACKAGE_PATH=""
    fi
    
    if [ -f "$LAMBDA_PACKAGE_PATH" ]; then
      echo "Lambda package created successfully!"
      PACKAGE_SIZE=$(du -h "$LAMBDA_PACKAGE_PATH" | cut -f1)
      PACKAGE_SIZE_BYTES=$(du -b "$LAMBDA_PACKAGE_PATH" | cut -f1)
      echo "Package size: $PACKAGE_SIZE"
      
      # Check if package exceeds Lambda's 50MB limit (52428800 bytes = 50MB)
      if [ "$PACKAGE_SIZE_BYTES" -gt 52428800 ]; then
        echo "⚠ WARNING: Package size exceeds Lambda's 50MB limit!"
        echo "Uploading package to S3 bucket: $BUCKET_NAME"
        
        # Generate S3 key with timestamp to avoid conflicts
        TIMESTAMP=$(date +%s)
        S3_KEY="lambda-packages/${LAMBDA_FUNCTION_NAME}-${TIMESTAMP}.zip"
        
        # Upload to S3
        if awslocal s3 cp "$LAMBDA_PACKAGE_PATH" "s3://${BUCKET_NAME}/${S3_KEY}" --region $REGION 2>&1; then
          echo "Package uploaded to S3: s3://${BUCKET_NAME}/${S3_KEY}"
          USE_S3=true
        else
          echo "ERROR: Failed to upload package to S3"
          echo "Skipping Lambda function creation"
          LAMBDA_PACKAGE_PATH=""
        fi
      fi
    else
      echo "Failed to create Lambda package"
      echo "Skipping Lambda function creation"
      LAMBDA_PACKAGE_PATH=""
    fi
  fi
  fi
fi

# Proceed with Lambda function creation if package exists
if [ -f "$LAMBDA_PACKAGE_PATH" ]; then
  echo "Lambda package found, creating/updating function..."
  
  # Build environment variables for Lambda
  # Environment variables from .env are already available via docker-compose env_file
  # in the standalone compose. In the shared local stack LocalStack carries a
  # different env, so fall back to the service .env mounted next to the source.
  if [ -z "${LAMBDA_ENV_VARS_FROM_FILE:-}" ] && [ -f "$LAMBDA_SOURCE/.env" ]; then
    LAMBDA_ENV_VARS_FROM_FILE="$LAMBDA_SOURCE/.env"
  fi
  if [ -n "${LAMBDA_ENV_VARS_FROM_FILE:-}" ] && [ -f "${LAMBDA_ENV_VARS_FROM_FILE}" ]; then
    echo "Loading environment variables from file: ${LAMBDA_ENV_VARS_FROM_FILE}"
    set -a
    source "${LAMBDA_ENV_VARS_FROM_FILE}"
    set +a
  fi
  
  # Build Variables parameter in format Variables=key1=value1,key2=value2
  # Exclude AWS/LocalStack internal variables and shell-specific ones
  LAMBDA_ENV_ARGS=()
  ENV_VARS_ARRAY=()
  
  # Parse environment variables, handling values that may contain '='
  while IFS= read -r line; do
    # Skip lines that don't match our filter
    if echo "$line" | grep -qE '^(AWS_|LOCALSTACK_|HOME=|PATH=|PWD=|SHELL=|USER=|SHLVL=|_=|TERM=|HOSTNAME=|LAMBDA_|S3_|REGION=|BUCKET_|FUNCTION_)'; then
      continue
    fi
    
    # Extract variable name (everything before first =)
    var="${line%%=*}"
    # Extract value (everything after first =)
    value="${line#*=}"
    
    # Skip empty variables
    if [ -z "$var" ] || [ -z "$value" ]; then
      continue
    fi
    
    # Add to array (format: Key=Value)
    ENV_VARS_ARRAY+=("${var}=${value}")
  done < <(env | sort -u)
  
  if [ ${#ENV_VARS_ARRAY[@]} -gt 0 ]; then
    # Build JSON format for environment variables
    # AWS CLI expects: --environment '{"Variables":{"Key1":"Value1","Key2":"Value2"}}'
    JSON_VARS=""
    FIRST=true
    
    for var_value in "${ENV_VARS_ARRAY[@]}"; do
      # Split key=value
      var="${var_value%%=*}"
      value="${var_value#*=}"
      
      # Escape quotes and backslashes in values for JSON
      escaped_value=$(echo "$value" | sed 's/\\/\\\\/g' | sed 's/"/\\"/g')
      
      if [ "$FIRST" = true ]; then
        JSON_VARS="\"${var}\":\"${escaped_value}\""
        FIRST=false
      else
        JSON_VARS="${JSON_VARS},\"${var}\":\"${escaped_value}\""
      fi
    done
    
    # Build the complete JSON structure
    ENV_JSON="{\"Variables\":{${JSON_VARS}}}"
    
    # Build the environment parameter for AWS CLI
    LAMBDA_ENV_ARGS=("--environment" "$ENV_JSON")
    echo "Passing ${#ENV_VARS_ARRAY[@]} environment variable(s) to Lambda function..."
  else
    echo "No environment variables to pass to Lambda function"
  fi
  
  # Determine code source (S3 or local zip file)
  # create-function uses --code for S3, update-function-code uses --s3-bucket and --s3-key
  CREATE_CODE_ARGS=()
  UPDATE_CODE_ARGS=()
  if [ "$USE_S3" = true ] && [ -n "$S3_KEY" ]; then
    CREATE_CODE_ARGS=("--code" "S3Bucket=${BUCKET_NAME},S3Key=${S3_KEY}")
    UPDATE_CODE_ARGS=("--s3-bucket" "${BUCKET_NAME}" "--s3-key" "${S3_KEY}")
    echo "Using S3 location for Lambda code: s3://${BUCKET_NAME}/${S3_KEY}"
  else
    CREATE_CODE_ARGS=("--zip-file" "fileb://$LAMBDA_PACKAGE_PATH")
    UPDATE_CODE_ARGS=("--zip-file" "fileb://$LAMBDA_PACKAGE_PATH")
    echo "Using local zip file for Lambda code"
  fi
  
  # Check if Lambda function already exists
  EXISTING_ARCH=""
  if awslocal lambda get-function --function-name $LAMBDA_FUNCTION_NAME --region $REGION >/tmp/lambda-get-function.json 2>/dev/null; then
    EXISTING_ARCH=$(python3 -c "import json; print(json.load(open('/tmp/lambda-get-function.json'))['Configuration'].get('Architectures', ['x86_64'])[0])" 2>/dev/null || echo "x86_64")
    if [ "$EXISTING_ARCH" != "$LAMBDA_ARCH" ]; then
      echo "Lambda architecture changed ($EXISTING_ARCH -> $LAMBDA_ARCH), recreating function..."
      awslocal lambda delete-function --function-name $LAMBDA_FUNCTION_NAME --region $REGION 2>&1 || true
    fi
  fi

  if awslocal lambda get-function --function-name $LAMBDA_FUNCTION_NAME --region $REGION 2>&1 | grep -q "ResourceNotFoundException"; then
    echo "Creating Lambda function..."
    if [ ${#LAMBDA_ENV_ARGS[@]} -gt 0 ]; then
      awslocal lambda create-function \
        --function-name $LAMBDA_FUNCTION_NAME \
        --runtime python3.13 \
        --role $LAMBDA_ROLE \
        --handler lambda_handler.handler \
        --architectures "$LAMBDA_ARCH" \
        "${CREATE_CODE_ARGS[@]}" \
        --timeout 300 \
        --memory-size 512 \
        "${LAMBDA_ENV_ARGS[@]}" \
        --region $REGION 2>&1 && {
        echo "Lambda function '$LAMBDA_FUNCTION_NAME' created successfully with environment variables!"
      } || {
        echo "Lambda function creation failed"
      }
    else
      awslocal lambda create-function \
        --function-name $LAMBDA_FUNCTION_NAME \
        --runtime python3.13 \
        --role $LAMBDA_ROLE \
        --handler lambda_handler.handler \
        --architectures "$LAMBDA_ARCH" \
        "${CREATE_CODE_ARGS[@]}" \
        --timeout 300 \
        --memory-size 512 \
        --region $REGION 2>&1 && {
        echo "Lambda function '$LAMBDA_FUNCTION_NAME' created successfully!"
      } || {
        echo "Lambda function creation failed"
      }
    fi
  else
    echo "Lambda function '$LAMBDA_FUNCTION_NAME' already exists, updating code..."
    awslocal lambda update-function-code \
      --function-name $LAMBDA_FUNCTION_NAME \
      "${UPDATE_CODE_ARGS[@]}" \
      --region $REGION 2>&1 && {
      echo "Lambda function code updated!"
      
      # Update environment variables if they exist
      if [ ${#LAMBDA_ENV_ARGS[@]} -gt 0 ]; then
        echo "Updating Lambda function environment variables..."
        awslocal lambda update-function-configuration \
          --function-name $LAMBDA_FUNCTION_NAME \
          "${LAMBDA_ENV_ARGS[@]}" \
          --region $REGION 2>&1 && {
          echo "Lambda function environment variables updated!"
        } || {
          echo "Failed to update Lambda function environment variables"
        }
      fi
    } || {
      echo "Lambda function update failed"
    }
  fi
else
  echo "Lambda package not available, skipping Main Lambda function creation"
fi

echo "LocalStack initialization complete!"