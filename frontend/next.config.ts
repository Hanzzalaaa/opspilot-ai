import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  // Keep file tracing inside this folder so the standalone build has a flat layout (server.js at its root).
  outputFileTracingRoot: __dirname,
};

export default config;
