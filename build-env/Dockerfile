# The container the image is built in (docs/image.md, "Setting up a build host").
FROM jdxcode/mise:2026.12.21@sha256:8eef8038d0896623077a810dd6bfd9cf8056a7534f672d5569565f6ab3d3d9da AS mise
FROM ghcr.io/siemens/kas/kas:5.5@sha256:4b210b0be3c887875973c4f4c35470b4ecf3edd2346c9de1bdd33feae5b86e94
USER root
# debugfs and e2fsck read the built image; systemd-analyze and systemctl check its units.
RUN apt-get update && apt-get install -y --no-install-recommends e2fsprogs systemd && rm -rf /var/lib/apt/lists/*
COPY --from=mise /usr/local/bin/mise /usr/local/bin/mise
# The user it runs as
ARG BUILDER_UID=1000
ARG BUILDER_GID=1000
RUN groupmod -o -g "$BUILDER_GID" builder && usermod -o -u "$BUILDER_UID" -g "$BUILDER_GID" builder \
 && install -d -o builder -g builder /cache/sstate-cache /cache/downloads
USER builder
