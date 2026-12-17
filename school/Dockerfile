# Школьная платформа «Робот-ұстаз» (отдельно от образа жюри).
# Сборка из корня репозитория:  docker build -f school/Dockerfile -t robot-ustaz .
# Запуск:  docker run -p 8080:8080 -v ustaz-data:/data -e ADMIN_PASSWORD=... robot-ustaz
FROM python:3.12-slim
WORKDIR /srv
RUN pip install --no-cache-dir "fastapi>=0.110" "uvicorn>=0.29" "pydantic>=2.6" "requests>=2.31"
COPY app/__init__.py app/leak.py app/
COPY school/ school/
ENV SCHOOL_DB=/data/school.db TUTOR_URL=http://host.docker.internal:8000
RUN mkdir -p /data
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "school.server:app", "--host", "0.0.0.0", "--port", "8080"]
