FROM node:24.22.3-bookworm@sha256:2f6533894e81c654764273b03a065aa3265fa50db292ba8348b6c4bb77233e98
COPY . /opt/unfold/
RUN set -eu; digest="$(sha256sum /usr/local/bin/node | cut -d ' ' -f 1)"; \
    test "$(tr -d '\n' </opt/unfold/.runtime-node)" = "$digest"; \
    mkdir -p "/opt/runtimes/node-$digest/bin"; \
    ln -s /usr/local/bin/node "/opt/runtimes/node-$digest/bin/node"
ENV HOME=/workspace ORCA_USER_DATA=/workspace/.unfold
RUN mkdir /workspace && chown 1000:1000 /workspace
WORKDIR /workspace
USER 1000:1000
ENTRYPOINT ["node", "/opt/unfold/orcad-server.js", "--bind", "0.0.0.0", "--port", "6770", "--no-pairing", "--refuse-public", "--json"]
