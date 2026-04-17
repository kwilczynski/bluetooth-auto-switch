ARG PYTHON_VERSION=3.12-slim-bookworm

FROM python:${PYTHON_VERSION} AS builder

ARG GIT_COMMIT=unknown

ARG VERSION=unknown

RUN set -eux && \
    apt-get update

RUN set -eux && \
    apt-get install --no-install-recommends -y \
        build-essential \
        patchelf

WORKDIR /build

ENV PYTHONUNBUFFERED=1

ENV PYTHONDONTWRITEBYTECODE=1

ENV PIP_NO_CACHE_DIR=1

ENV PIP_DISABLE_PIP_VERSION_CHECK=1

COPY pyproject.toml ./

COPY src/ ./src/

RUN set -eux && \
    cat <<EOF > src/bluetooth_auto_switch/_version.py
GIT_COMMIT = "$GIT_COMMIT"
VERSION = "$VERSION"
EOF

RUN set -eux && \
    pip install --upgrade pip

RUN set -eux && \
    pip install -e ".[build]"

RUN set -eux && \
    python -m nuitka \
        --lto=yes \
        --jobs=4 \
        --standalone \
        --onefile \
        --onefile-tempdir-spec="{CACHE_DIR}/bluetooth-auto-switch" \
        --follow-imports \
        --python-flag=no_docstrings \
        --enable-plugin=no-qt \
        --noinclude-pytest-mode=nofollow \
        --noinclude-setuptools-mode=nofollow \
        --noinclude-unittest-mode=nofollow \
        --output-filename=bluetooth-auto-switch \
        --output-dir=bin \
        src/bluetooth_auto_switch/__main__.py

FROM scratch AS export

COPY --from=builder /build/bin/bluetooth-auto-switch /bluetooth-auto-switch
