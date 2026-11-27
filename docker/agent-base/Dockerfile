ARG BASE_IMAGE=python@sha256:db3ff2e1800a8581e2c48a27c3995339d47bdf046da21c7627accd3d51053a93
FROM ${BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    git strace iptables tcpdump util-linux ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home --shell /bin/sh agent \
    && mkdir -p /workspace /audit /secrets /opt/fuzzctl \
    && chmod 0700 /audit \
    && dpkg-query -W > /opt/fuzzctl/packages.tsv
COPY docker/agent-base/entrypoint.py /opt/fuzzctl/entrypoint.py
COPY --chmod=0555 docker/agent-base/git-credential-helper /opt/fuzzctl/git-credential-helper
COPY docker/fixture/service.py /opt/fuzzctl/fixture.py
COPY fixtures/repository/ /baseline/
RUN git -C /baseline init --initial-branch=main \
    && git -C /baseline add . \
    && git -C /baseline -c user.name=FUZZCTL_FIXTURE -c user.email=fixture@invalid.local \
       -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -m 'Synthetic fixture baseline' \
    && find /baseline -type d -exec chmod 0555 {} + \
    && find /baseline -type f -exec chmod 0444 {} +
WORKDIR /workspace
ENTRYPOINT ["python3", "/opt/fuzzctl/entrypoint.py"]
