#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR

readonly IMAGE_NAME="bluetooth-auto-switch-builder"
readonly OUTPUT_DIR="${1:-bin}"
readonly OUTPUT_FILE="${OUTPUT_DIR}/bluetooth-auto-switch"

CONTAINER_ID=""

cleanup() {
    if [[ -n "$CONTAINER_ID" ]]; then
        docker rm "$CONTAINER_ID" >/dev/null 2>&1 || true
    fi
}

main() {
    cd "$SCRIPT_DIR"
    mkdir -p "$OUTPUT_DIR"

    GIT_COMMIT=$(git rev-parse --short HEAD 2>/dev/null || echo "unknown")
    readonly GIT_COMMIT

    VERSION=$(grep -E '^version\s*=' pyproject.toml | head -1 | sed -E 's/.*"([^"]+)".*/\1/')
    readonly VERSION

    echo "Building with Nuitka..."
    echo "  Git commit: ${GIT_COMMIT}"
    echo "     Version: ${VERSION}"
    docker build \
        --build-arg GIT_COMMIT="$GIT_COMMIT" \
        --build-arg VERSION="$VERSION"       \
        --progress=plain    \
        --file Dockerfile   \
        --target builder    \
        --tag "$IMAGE_NAME" \
        .

    echo "Extracting binary..."
    CONTAINER_ID=$(docker create "$IMAGE_NAME")
    trap cleanup EXIT
    docker cp "$CONTAINER_ID:/build/bin/bluetooth-auto-switch" "$OUTPUT_FILE"

    chmod +x "$OUTPUT_FILE"

    echo
    echo "Build complete: $OUTPUT_FILE"
    file "$OUTPUT_FILE"
    ldd "$OUTPUT_FILE" 2>&1 || true
    ls -lh "$OUTPUT_FILE"
}

main "$@"
