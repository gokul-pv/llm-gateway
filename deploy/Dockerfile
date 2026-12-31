# One image for the control API and the gateway. Settings come from outside.
#
#   docker build --file deploy/Dockerfile --target product --tag llm-gateway:dev .
#   docker run --rm --read-only llm-gateway:dev backend.gateway.app:app --port 8002
#
# Every base image is fixed by its digest, because a tag can be moved.

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS page
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
WORKDIR /page
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend ./
RUN pnpm build

FROM ghcr.io/astral-sh/uv:0.11.18@sha256:78bc42400d77b0678ba95765305c826652ed5431f399257271dda681d0318f03 AS uv

FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS packages
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv export --locked --no-default-groups --output-file needed.txt --quiet \
 && uv pip install --system --require-hashes --no-deps --compile-bytecode --target /packages --requirement needed.txt
# What Python itself needs, without pip, tests and the parts for programs with a window. The note about
# zlib keeps it visible for the scan.
RUN rm -rf /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/ensurepip \
    /usr/local/lib/python3.13/test /usr/local/lib/python3.13/idlelib /usr/local/lib/python3.13/tkinter \
 && mkdir -p /python/usr/local/bin /python/usr/local/lib /python/var/lib/dpkg/status.d /python/usr/lib/x86_64-linux-gnu \
 && cp /usr/local/bin/python3.13 /python/usr/local/bin/ \
 && cp -a /usr/local/lib/libpython3.13.so* /usr/local/lib/python3.13 /python/usr/local/lib/ \
 && cp -a /usr/lib/x86_64-linux-gnu/libz.so.1* /python/usr/lib/x86_64-linux-gnu/ \
 && dpkg --status zlib1g > /python/var/lib/dpkg/status.d/zlib1g

# No shell, no package manager, and user 65532 instead of root.
FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd AS product
COPY --from=packages /python /
COPY --from=packages /packages /packages
COPY backend/control /app/backend/control
COPY backend/gateway /app/backend/gateway
COPY backend/migrations /app/backend/migrations
COPY backend/shared /app/backend/shared
COPY --from=page /page/dist /app/frontend/dist
WORKDIR /app
ENV PYTHONPATH=/app:/packages PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["/usr/local/bin/python3.13", "-m"]
CMD ["uvicorn", "--help"]

# Only for a test cluster: the same image, plus the pretend providers and the pretend GitHub. They
# are not in the product, because such a swap could send people's keys to another address.
FROM product AS pretend
COPY backend/tests /app/backend/tests
COPY experiments/common /app/experiments/common

FROM product
