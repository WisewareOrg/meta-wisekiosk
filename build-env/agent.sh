#!/bin/sh
# Connects this container to Jenkins as the agent AGENT_NAME of JENKINS_URL, with the secret in /agent-secret/secret.
set -eu

if ! [ -s /agent-secret/secret ]; then
  echo 'no agent secret in /agent-secret/secret' >&2
  exit 1
fi

exec /opt/java/openjdk/bin/java -jar /usr/share/jenkins/agent.jar \
  -url "$JENKINS_URL" \
  -webSocket \
  -name "$AGENT_NAME" \
  -secret @/agent-secret/secret \
  -workDir /builder/agent
