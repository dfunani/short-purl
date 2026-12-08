FROM public.ecr.aws/lambda/python:3.13

WORKDIR ${LAMBDA_TASK_ROOT}

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ${LAMBDA_TASK_ROOT}/

RUN uv export --frozen --no-dev --no-emit-project -o /tmp/requirements.txt && \
    uv pip install --system --no-cache -r /tmp/requirements.txt

COPY . ${LAMBDA_TASK_ROOT}

COPY --from=public.ecr.aws/datadog/lambda-extension:102 /opt/. /opt/

RUN curl -O https://lambda-insights-extension.s3.ap-northeast-1.amazonaws.com/amazon_linux/lambda-insights-extension.rpm && \
    rpm -U lambda-insights-extension.rpm && \
    rm -f lambda-insights-extension.rpm

ENV PYTHONPATH=${LAMBDA_TASK_ROOT}

EXPOSE 8000

CMD ["datadog_lambda.handler.handler"]
