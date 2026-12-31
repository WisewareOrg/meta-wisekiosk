# The build environment (docs/image.md, "The build environment"). A changed byte in this directory makes a new one:
# tools/check-build-env.sh compares it with the copy each image carries.

FROM jdxcode/mise:2026.12.20@sha256:9ca62459bad917fc9f84a46fd2fcd75bdc289c68ed64b043688b93eeb8821f72 AS mise
FROM jenkins/inbound-agent:latest-jdk21@sha256:2e9657263a6eec5c87f7230e039f4105fc2b61d93e80e2f300a74ca50f79d3a2 AS jenkins
FROM ghcr.io/jsmith212/bakery:v0.4.0@sha256:4cde03b531c93ded54ca14ad40c5f899588c929116a92e16f2cb0b3ff3044020 AS bakery

FROM ghcr.io/siemens/kas/kas:5.5@sha256:4b210b0be3c887875973c4f4c35470b4ecf3edd2346c9de1bdd33feae5b86e94 AS build-env
USER root
# The day of the snapshot.debian.org archive that every Debian package here comes from, the kas image's own included.
ARG DEBIAN_SNAPSHOT=20261218
# The kas image names the archive in a comment beside each source, which this turns into the source. An upgrade of the
# locales package removes the locale BitBake needs, so it is made again.
RUN sed -i -E -e '/^URIs:/d' \
      -e "s|^# (http://snapshot[.].*/)[0-9]+T[0-9]+Z$|URIs: \1${DEBIAN_SNAPSHOT}T000000Z|" \
      /etc/apt/sources.list.d/debian.sources \
 && echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/snapshot \
 && apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends \
      e2fsprogs golang-go iputils-ping nginx-light openssl procps systemd \
 && localedef -i en_US -f UTF-8 en_US.UTF-8 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=mise /usr/local/bin/mise /usr/local/bin/mise
# The user a container runs as: bind-mounted files stay that user's own.
ARG BUILDER_UID=1000
ARG BUILDER_GID=1000
RUN groupmod -o -g "$BUILDER_GID" builder && usermod -o -u "$BUILDER_UID" -g "$BUILDER_GID" builder
COPY . /usr/share/build-env/
# One commit of each layer is fetched, not its history.
ENV BUILD_ENV_DEFINITION=/usr/share/build-env KAS_CLONE_DEPTH=1
USER builder
WORKDIR /builder
ENTRYPOINT []
CMD ["bash"]

# The build environment as a Jenkins agent: what connects it, and what tools/cache-push.sh uploads with.
FROM build-env AS agent
COPY --from=jenkins /opt/java/openjdk /opt/java/openjdk
COPY --from=jenkins /usr/share/jenkins/agent.jar /usr/share/jenkins/agent.jar
COPY --from=bakery /bakery /usr/local/bin/bakery
CMD ["sh", "-c", "[ -s /agent-secret/secret ] || { echo 'no agent secret in /agent-secret/secret' >&2; exit 1; }; exec /opt/java/openjdk/bin/java -jar /usr/share/jenkins/agent.jar -url \"$JENKINS_URL\" -webSocket -name \"$AGENT_NAME\" -secret @/agent-secret/secret -workDir /builder/agent"]
