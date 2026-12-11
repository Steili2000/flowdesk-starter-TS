import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  // Webhook-Secret kommt aus der Umgebungsdatei im Repo-Root und bleibt im Dev-Server (nie im Browser-Bundle).
  const env = loadEnv(mode, fileURLToPath(new URL("..", import.meta.url)), "");
  const webhookHeader: Record<string, string> = env.WEBHOOK_SECRET ? { "x-flowdesk-secret": env.WEBHOOK_SECRET } : {};

  return {
    plugins: [react()],
    // Eine zentrale Umgebungsdatei im Repo-Root; ins Browser-Bundle gelangen nur Variablen mit Präfix VITE_.
    envDir: fileURLToPath(new URL("..", import.meta.url)),
    server: {
      host: true,
      port: 5173,
      proxy: {
        // Muss vor "/api" stehen: ergänzt das Secret nur für die Störungsmeldung.
        "/api/webhooks/stoerung": { target: "http://localhost:8000", changeOrigin: true, headers: webhookHeader },
        "/api": { target: "http://localhost:8000", changeOrigin: true },
        "/mock": { target: "http://localhost:8000", changeOrigin: true },
        "/health": { target: "http://localhost:8000", changeOrigin: true },
        "/bereit": { target: "http://localhost:8000", changeOrigin: true },
      },
    },
  };
});
