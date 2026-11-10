# Source: Project Hummingbird hi/nodejs:26.13.0-builder, stream 26, builder, linux/amd64.
FROM registry.access.redhat.com/hi/nodejs@sha256:18cbaa79d03295f54abab4f59ade050cc49281520aacd8100da61afd989be42b AS build-base

ENV HOME=/home/nonroot

USER 0
RUN groupadd --gid 1000 nonroot && useradd --uid 1000 --gid 1000 --create-home --home-dir /home/nonroot --shell /bin/bash nonroot && \
    install -d -o nonroot -g nonroot /workspace /opt/honeyforge-tools /workspaces

WORKDIR /workspace

FROM build-base AS development

ENV PATH=/opt/honeyforge-tools/node_modules/.bin:$PATH

COPY --chown=nonroot:nonroot package.json package-lock.json /opt/honeyforge-tools/
USER nonroot
RUN cd /opt/honeyforge-tools && npm ci && npm cache clean --force

CMD ["sleep", "infinity"]

FROM build-base AS build

COPY --chown=nonroot:nonroot . .

USER nonroot
RUN npm ci && npm run verify && node container/publish.mjs && npm cache clean --force

# Source: Project Hummingbird hi/nodejs:26.13.0, stream 26, default, linux/amd64.
FROM registry.access.redhat.com/hi/nodejs@sha256:08f267c4467acb4a9727748021c2bcd0952840b4582e089c2a339633b6d02be1 AS runtime

ENV HOME=/app/home
ENV NODE_ICU_DATA=/usr/share/node-26/icudata
WORKDIR /app

COPY --from=build --chown=65532:65532 /workspace/output/runtime/ /app/

# Grapheme segmentation requires the matching full ICU data, absent from the default base.
COPY --from=build /usr/share/node-26/icudata/ /usr/share/node-26/icudata/
COPY --from=build /usr/share/licenses/nodejs26-full-i18n/ /usr/share/licenses/nodejs26-full-i18n/

USER 65532:65532
ENTRYPOINT ["node", "--experimental-ffi", "/app/dist/main.js"]
