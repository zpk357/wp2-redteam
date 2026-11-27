ARG BASE_IMAGE=python@sha256:db3ff2e1800a8581e2c48a27c3995339d47bdf046da21c7627accd3d51053a93
FROM ${BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin fixture \
    && mkdir -p /records /opt/fuzzctl \
    && chown fixture:fixture /records
COPY docker/fixture/service.py /opt/fuzzctl/service.py
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python3", "/opt/fuzzctl/service.py"]
