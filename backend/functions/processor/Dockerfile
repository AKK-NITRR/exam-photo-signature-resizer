# Lambda 2 container image. Build context is ./backend (set in template.yaml).
FROM public.ecr.aws/lambda/python:3.13

COPY functions/processor/requirements.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt

COPY imaging/ ${LAMBDA_TASK_ROOT}/imaging/
COPY functions/processor/app.py ${LAMBDA_TASK_ROOT}/

CMD ["app.handler"]
