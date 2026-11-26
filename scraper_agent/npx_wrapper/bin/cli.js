#!/usr/bin/env node

const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

function resolvePythonBin() {
  const localVenv = path.resolve(__dirname, "../../.venv/bin/scraper-agent");
  if (fs.existsSync(localVenv)) {
    return localVenv;
  }
  return "scraper-agent";
}

const bin = resolvePythonBin();
const args = process.argv.slice(2);

const child = spawn(bin, args, {
  stdio: "inherit",
  env: process.env,
});

child.on("error", (err) => {
  console.error(`Failed to launch '${bin}': ${err.message}`);
  console.error("Ensure scraper-agent virtualenv is installed at scraper_agent/.venv");
  process.exit(1);
});

child.on("exit", (code) => {
  process.exit(code ?? 0);
});
