#!/usr/bin/env bash
# Fetch upstream Unity Catalog (branch `ontology`) and install its Python knowledge client/connector framework.
set -euo pipefail
UP=${UPSTREAM_DIR:-.upstream/unitycatalog}
if [ ! -d "$UP" ]; then
  git clone --depth 1 -b ontology https://github.com/unitycatalog/unitycatalog "$UP"
fi
pip install -q -e "$UP/ai/knowledge"
