import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true,
    port: 5173,
    watch: {
      // 编辑器/工具写入时的临时文件会导致 Windows 上 EBUSY，直接忽略
      ignored: ["**/*.tmp", "**/*.tmpdir/**", "**/.*.tmp/**", "**/.~*"],
    },
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
