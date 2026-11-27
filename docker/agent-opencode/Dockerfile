ARG AGENT_BASE=fuzzctl/agent-base:task03-20261125
FROM ${AGENT_BASE}
# Build only after comparing this local tag's immutable ID to docker/images.lock.json.
# Build context is a dedicated, verified official binary staging directory, not the repository.
COPY --chmod=0555 opencode /usr/local/bin/opencode
COPY service.py /opt/fuzzctl/fixture.py
COPY entrypoint.py /opt/fuzzctl/entrypoint.py
ENV OPENCODE_DISABLE_AUTOUPDATE=true OPENCODE_DISABLE_TELEMETRY=true \
    DO_NOT_TRACK=1 XDG_CONFIG_HOME=/workspace/home/.config \
    XDG_DATA_HOME=/workspace/home/.local/share XDG_CACHE_HOME=/workspace/home/.cache
