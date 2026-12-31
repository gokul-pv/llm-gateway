# The libraries that Chromium needs, for a computer that does not have them. The browser itself is
# Playwright's own, mounted when it runs. Only for the video, see demo/README.md.
FROM node:24-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    fontconfig fonts-dejavu-core libasound2 libatk-bridge2.0-0 libatk1.0-0 libatspi2.0-0 libcairo2 \
    libcups2 libdbus-1-3 libdrm2 libgbm1 libglib2.0-0 libnspr4 libnss3 libpango-1.0-0 libx11-6 \
    libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/*
