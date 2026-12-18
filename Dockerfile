# BuildKit selects the target from the pinned multi-architecture image indexes.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS slim

# Linux ARM64 lacks upstream binary wheels for these two pinned releases.
# Compile only those packages. Keep compilers and build helpers out of runtime.
FROM python:3.12-bookworm@sha256:d1f53c761efb83cc3c238a8ee02e85384c7482f2b282fcbc817e5a38e3d55cd7 AS arm-builder
WORKDIR /build
COPY requirements.lock docker/arm64-build.lock ./
RUN --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi && \
    python -m pip install --only-binary=:all: --require-hashes --no-cache-dir -r arm64-build.lock && \
    awk '/^[^ ]/{selected=($0 ~ /^(ecos|scikit-survival)==/)} selected' requirements.lock > source.lock && \
    python -m pip install --no-build-isolation --no-deps --no-cache-dir --require-hashes \
        --target /extensions -r source.lock

FROM slim AS runtime-arm64
COPY --from=arm-builder /extensions/ /usr/local/lib/python3.12/site-packages/
FROM slim AS runtime-amd64

FROM runtime-${TARGETARCH}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 HOME=/tmp MPLCONFIGDIR=/tmp/mpl
WORKDIR /app
COPY requirements.lock ./
# An optional CA bundle is mounted during dependency installation only.
RUN --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi && \
    python -m pip install --only-binary=:all: --require-hashes --no-cache-dir -r requirements.lock && \
    python -m pip check && \
    groupadd --gid 10001 oncolens && useradd --uid 10001 --gid 10001 --no-create-home oncolens && \
    mkdir -m 0555 data && mkdir -m 0700 artifacts && chown oncolens:oncolens artifacts
COPY bcp/ ./bcp/
COPY config.yaml ./
RUN chmod -R a=rX bcp config.yaml
USER 10001:10001
ENTRYPOINT ["python","-m","bcp"]
CMD ["serve"]
