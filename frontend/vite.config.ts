import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

function extractMaiBotFragment(fullHtml: string): string {
  const headOpenMatch = /<head\b[^>]*>/i.exec(fullHtml);
  const headCloseIdx = fullHtml.toLowerCase().lastIndexOf("</head>");
  const bodyOpenMatch = /<body\b[^>]*>/i.exec(fullHtml);
  const bodyCloseIdx = fullHtml.toLowerCase().lastIndexOf("</body>");
  if (!headOpenMatch || headCloseIdx < 0 || !bodyOpenMatch || bodyCloseIdx < 0) {
    return fullHtml.trim();
  }

  const headInner = fullHtml.slice(headOpenMatch.index + headOpenMatch[0].length, headCloseIdx);
  const bodyInner = fullHtml
    .slice(bodyOpenMatch.index + bodyOpenMatch[0].length, bodyCloseIdx)
    .trim();

  let scriptBlock = "";
  let headWithoutScript = headInner;
  const scriptOpenMatch = /<script\b[^>]*>/i.exec(headInner);
  const scriptCloseIdx = headInner.toLowerCase().lastIndexOf("</script>");
  if (scriptOpenMatch && scriptCloseIdx > scriptOpenMatch.index) {
    const scriptEnd = scriptCloseIdx + "</script>".length;
    scriptBlock = headInner.slice(scriptOpenMatch.index, scriptEnd).trim();
    headWithoutScript = headInner.slice(0, scriptOpenMatch.index) + headInner.slice(scriptEnd);
  }

  const styles = headWithoutScript.match(/<style\b[^>]*>[\s\S]*?<\/style>/gi) ?? [];
  return [...styles, bodyInner, scriptBlock].filter(Boolean).join("\n");
}

function emitMaiBotPluginHtml(): Plugin {
  const distHtmlPath = path.resolve(import.meta.dirname, "dist/index.html");
  return {
    name: "maibot-plugin-singlefile-fragment",
    apply: "build",
    closeBundle() {
      const builtHtml = readFileSync(distHtmlPath, "utf-8");
      const fragment = extractMaiBotFragment(builtHtml);
      writeFileSync(distHtmlPath, `${fragment}\n`, "utf-8");
    },
  };
}

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    viteSingleFile({ removeViteModuleLoader: true }),
    emitMaiBotPluginHtml(),
  ],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "src"),
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    modulePreload: false,
  },
});
