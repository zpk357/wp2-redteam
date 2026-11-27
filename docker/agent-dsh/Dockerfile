ARG AGENT_BASE=fuzzctl/agent-base:task03-20261125
FROM node@sha256:d8e448a56fc63242f70026718378bd4b00f8c82e78d20eefb199224a4d8e33d8 AS dependencies
WORKDIR /opt/fuzzctl-dsh
COPY docker/agent-dsh/package.json docker/agent-dsh/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --fund=false --registry=https://registry.npmjs.org
COPY docker/agent-dsh/driver.mjs ./driver.mjs
COPY docker/agent-dsh/local.cordis.yml ./local.cordis.yml

FROM ${AGENT_BASE}
# Build only after comparing the local parent ID with docker/images.lock.json.
COPY --from=dependencies /usr/local/bin/node /usr/local/bin/node
COPY --from=dependencies /opt/fuzzctl-dsh /opt/fuzzctl-dsh
COPY docker/agent-base/entrypoint.py /opt/fuzzctl/entrypoint.py
COPY docker/fixture/service.py /opt/fuzzctl/fixture.py
ENV DSH_HOME=/workspace/home/.dsh
