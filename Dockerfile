FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -e .
COPY dbt ./dbt
COPY evals ./evals
COPY goal.yml ./
RUN useradd --create-home app && mkdir -p data out && chown -R app /app
USER app
ENTRYPOINT ["goalpost"]
