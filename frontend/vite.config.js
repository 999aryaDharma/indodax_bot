import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
const backendPort = process.env.BACKEND_PORT || process.env.PRODUCTION_API_PORT || "8001";
const researchPort = process.env.RESEARCH_API_PORT || "8101";
const systemPort = process.env.SYSTEM_API_PORT || "8102";
const ports = [backendPort, researchPort, systemPort];
if (ports.some(port => !/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535)
    || new Set(ports.map(Number)).size !== ports.length)
    throw new Error("Local API ports must be valid and distinct.");
export default defineConfig({
    plugins: [react()],
    test: { setupFiles: ["./src/test/setup.ts"], testTimeout: 20000 },
    server: {
        port: 5175,
        proxy: {
            "/api/v1/research": { target: `http://127.0.0.1:${researchPort}`, changeOrigin: true, rewrite: path => path.replace(/^\/api\/v1\/research(?=\/|\?|$)/, "/research") },
            "/api/v1/system": { target: `http://127.0.0.1:${systemPort}`, changeOrigin: true },
            "/api/v1": { target: `http://127.0.0.1:${backendPort}`, changeOrigin: true },
        },
    },
});
