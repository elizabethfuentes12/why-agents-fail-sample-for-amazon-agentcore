#!/bin/bash
set -e

# Builds lambda_tools/<name>/package for the GraphRAGStack Lambdas (ARM64, Python 3.13), no Docker.
cd "$(dirname "$0")/lambda_tools"

for name in build_graph query_knowledge_graph; do
  echo "Building lambda_tools/$name/package..."
  rm -rf "$name/package"
  uv pip install \
    --python-platform aarch64-manylinux2014 \
    --python-version 3.13 \
    --target="$name/package" \
    --only-binary=:all: \
    -r "$name/requirements.txt"
  cp "$name/lambda_function.py" "$name/package/"
done

echo "Done. Deploy with: cd cdk && INCLUDE_GRAPHRAG=1 cdk deploy GraphRAGStack"
