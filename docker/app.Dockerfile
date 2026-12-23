# DataHub AI web application: the Express API serving the built React UI on the same origin (Phase 9a, ADR-035).
#   docker compose --profile app up -d --build
# Stage 1 builds with all dependencies; stage 2 keeps only production dependencies and the compiled output.

FROM node:24.14.1-bookworm-slim AS build
# onnxruntime-node's install script would download ~285 MB of CUDA/TensorRT providers; the API runs on CPU only.
ENV ONNXRUNTIME_NODE_INSTALL=skip
WORKDIR /app
COPY package.json package-lock.json ./
COPY api/package.json api/
COPY web/package.json web/
RUN npm ci --no-audit --no-fund
COPY api/ api/
COPY web/ web/
RUN npm run build -w api && npm run build -w web

FROM node:24.14.1-bookworm-slim AS runtime
ENV NODE_ENV=production ONNXRUNTIME_NODE_INSTALL=skip
WORKDIR /app
COPY package.json package-lock.json ./
COPY api/package.json api/
COPY web/package.json web/
# Production dependencies of the API only (the UI is static files, it needs none at run time).
# The ONNX Runtime package bundles macOS and Windows binaries too (~225 MB); this image is Linux only.
RUN npm ci --omit=dev --workspace api --include-workspace-root=false --no-audit --no-fund \
 && rm -rf node_modules/onnxruntime-node/bin/napi-v6/darwin node_modules/onnxruntime-node/bin/napi-v6/win32 \
 && npm cache clean --force
COPY --from=build /app/api/dist api/dist
COPY --from=build /app/web/dist web/dist
# Not root: the `node` user (uid 1000) of the base image owns nothing it could overwrite in /app.
USER node
ENV API_HOST=0.0.0.0 API_PORT=3000 WEB_DIST_DIR=/app/web/dist
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=6 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/api/health').then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["node", "api/dist/server.js"]
