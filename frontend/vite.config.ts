import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// NOTE: Vite refuses unknown Host headers, so an on-prem instance joined by hostname needs its own.
const onpremHost = process.env.SEEFORCE_BASE_URL && new URL(process.env.SEEFORCE_BASE_URL).hostname;

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    allowedHosts: onpremHost ? [onpremHost] : undefined,
    proxy: {
      "/api": process.env.VITE_API_PROXY ?? "http://localhost:8000",
      "/accounts": {
        target: process.env.VITE_API_PROXY ?? "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
});
