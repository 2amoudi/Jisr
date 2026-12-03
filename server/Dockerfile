FROM python:3.12-slim
COPY jisr_relay.py /app/jisr_relay.py
VOLUME /data
EXPOSE 21116
CMD ["python", "/app/jisr_relay.py", "--port", "21116", "--data", "/data"]
