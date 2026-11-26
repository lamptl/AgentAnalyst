#!/usr/bin/env node
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");

const repoRoot = path.resolve(__dirname, "..");
const siblingVenvBin = path.resolve(repoRoot, "..", "scraper_agent", ".venv", "bin", "analyst-agent");
const localVenvBin = path.resolve(repoRoot, ".venv", "bin", "analyst-agent");

const bin = fs.existsSync(localVenvBin)
  ? localVenvBin
  : fs.existsSync(siblingVenvBin)
  ? siblingVenvBin
  : "analyst-agent";

const child = spawn(bin, process.argv.slice(2), { stdio: "inherit" });
child.on("exit", (code) => process.exit(code ?? 0));
