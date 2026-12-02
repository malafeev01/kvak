FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/libs/common:/srv/services/api:/srv/services/scheduler:/srv/services/scan_worker:/srv/services/notifier:/srv/services/watchdog:/srv/services/bot
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY libs libs
COPY services services
COPY db db
COPY scripts scripts
