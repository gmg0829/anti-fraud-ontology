#!/usr/bin/env bash
# Build + start the real UC OSS server (ontology branch) on :8080. Needs JDK 17 (downloads Temurin if absent).
set -euo pipefail
UP=${UPSTREAM_DIR:-.upstream/unitycatalog}
if ! command -v java >/dev/null 2>&1 && [ ! -x .jdk/bin/java ]; then
  ARCH=$(uname -m); [ "$ARCH" = "x86_64" ] && ARCH=x64
  mkdir -p .jdk && curl -sSL "https://api.adoptium.net/v3/binary/latest/17/ga/linux/${ARCH}/jdk/hotspot/normal/eclipse" | tar xz -C .jdk --strip-components=1
fi
[ -x .jdk/bin/java ] && export JAVA_HOME=$PWD/.jdk PATH=$PWD/.jdk/bin:$PATH
cd "$UP"
[ -f server/target/classpath ] || build/sbt -J-Xmx3g server/package
nohup bin/start-uc-server > /tmp/uc-server.log 2>&1 &
for i in $(seq 1 60); do curl -sf --noproxy '*' localhost:8080/api/2.1/unity-catalog/domains >/dev/null && echo "UC server up" && exit 0; sleep 2; done
echo "UC server did not come up; see /tmp/uc-server.log" >&2; exit 1
