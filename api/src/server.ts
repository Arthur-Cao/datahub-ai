/** Start the API: `npm run dev:api` (watch mode) or `npm start -w api`. Binds to 127.0.0.1 by default. */
import { createApp } from "./app.js";
import { embedderFor } from "./assistant/embedder.js";
import { ollamaLlm } from "./assistant/llm.js";
import { loadConfig, loadDotEnv } from "./config.js";
import { createDatabase } from "./db.js";

loadDotEnv();
const config = loadConfig();
const db = createDatabase(config.db);
const embedder = embedderFor(config.assistant.embeddingProvider, config.assistant.modelDir);
const llmConfig = config.assistant.llm;
const llm = llmConfig.provider === "ollama"
  ? { llm: ollamaLlm(llmConfig.url, llmConfig.model), timeoutMs: llmConfig.timeoutMs } : undefined;
const app = createApp({ db, auth: config.auth, embedder, webDistDir: config.api.webDistDir, llm });

const server = app.listen(config.api.port, config.api.host, () => {
  console.log(`DataHub API listening on http://${config.api.host}:${config.api.port} ` +
              `(database ${config.db.user}@${config.db.host}:${config.db.port}/${config.db.database}, least privilege; ` +
              `assistant embeddings: ${embedder.model}; LLM: ${llm ? `${llm.llm.model} via Ollama` : "none (extractive)"}` +
              `${config.api.webDistDir ? `; serving the UI from ${config.api.webDistDir}` : ""})`);
});

function shutdown(signal: string): void {
  console.log(`${signal} received, shutting down`);
  server.close(() => void db.end().then(() => process.exit(0)));
}
process.on("SIGINT", () => shutdown("SIGINT"));
process.on("SIGTERM", () => shutdown("SIGTERM"));
