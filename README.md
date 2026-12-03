# Web Scraping and Data Analysis Agents

Two interoperable Python packages for collecting web data, running analysis, and publishing reports with source provenance. Each package provides a command-line interface, a web workbench, and an MCP server.

| Package | Purpose | Local workbench | CLI | MCP server |
| :--- | :--- | :--- | :--- | :--- |
| [Web Scraper Agent](scraper_agent/README.md) | Browser-based data collection with interactive sign-in, pagination, structured extraction, and `_meta.source_url` provenance | `http://127.0.0.1:8000` | `scraper-agent` | `scraper-agent-mcp` |
| [Data Analyst Agent](analyst_agent/README.md) | Data preparation, 13 built-in skills, isolated repair drafts with reviewed application, custom skills, and integrity checks | `http://127.0.0.1:8001` | `analyst-agent` | `analyst-agent-mcp` |

The Scraper and Analyst workbenches offer English and Vietnamese through the **EN / VI** controls. User requests, source records, AI-generated reports, and logs retain their original content. CLI/MCP interfaces and default examples use English.

---

## Quick Start

### 1. Install the packages

Run these commands from the workspace root. Python 3.9 or later is required.

```bash
python3 -m venv scraper_agent/.venv
./scraper_agent/.venv/bin/pip install -e "./agent_ai" -e "./scraper_agent[dev]" -e "./analyst_agent[dev]"
./scraper_agent/.venv/bin/playwright install chromium
```

For account-based AI, install the [Codex CLI](https://developers.openai.com/codex/cli), then open **AI Connection** in either workbench, sign in with ChatGPT, select a model, and click **Use as primary AI**. An existing Codex ChatGPT sign-in is detected automatically. Both workbenches share the selection; no API key or model variable in `.env` is required. See [AI connections](agent_ai/README.md) for setup and limits.

For Gemini account sign-in, install the official Antigravity CLI locally, then select **Gemini / Google** in AI Connection:

```bash
./scraper_agent/.venv/bin/python agent_ai/scripts/install_google_runtime.py
```

Choose **Sign in with Google** if needed, complete the browser authorization, select a model, and click **Use as primary AI**. Antigravity manages Google account credentials; workbench settings and inference workspaces are isolated. This flow does not require `GEMINI_API_KEY`. Google moved personal-account access from Gemini CLI to Antigravity CLI on June 18, 2026; see the [official transition announcement](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/).

API providers and local models remain optional. Configure them using each package's `.env.example`, then choose **Use existing API or local-model configuration** in AI Connection. See the package READMEs for extraction modes, authentication, and HTTP access settings.

### 2. Start the workbenches

```bash
# Terminal 1: Web Scraper Agent (port 8000)
./scraper_agent/.venv/bin/scraper-agent serve --port 8000

# Terminal 2: Data Analyst Agent (port 8001)
./scraper_agent/.venv/bin/analyst-agent serve --port 8001
```

You can also run `./start_all.sh` to start both workbenches together, or verify your setup first with:

```bash
./scraper_agent/.venv/bin/scraper-agent doctor
./scraper_agent/.venv/bin/analyst-agent doctor
```

The combined launcher opens both workbenches after startup. Press **Ctrl+C** in its terminal to stop both hosts. If either host exits or cannot start, the launcher stops and reaps the other host as well.

### Browser workflow

1. Connect the primary AI in **AI Connection**, or use Markdown/CSS extraction and deterministic analysis without AI.
2. Scrape a URL in Scraper, then select its output in Analyst. Alternatively, upload a dataset or configure an embedded scraping task.
3. Enter your question, then choose results. **Customize analysis tools** exposes the available skills; **More settings** contains model and reference-project options. With AI configured, **Let AI clarify my request** clarifies the prompts and automatically adds matching skills/parameters (`recommended_skills`, `recommended_params`) when applied. Use **Review with AI** to preview the rewritten request, auto-added skills/parameters, assumptions, and any questions, click **Restore original** to undo all changes, or turn it off to use your original text. See [request normalization](agent_ai/README.md#normalize-requests-before-running). **Descriptive Scenario Bounds** accepts a numeric field such as `price_num`. For code comparison or repair, open **Choose folder**, enter the project's absolute path, and click **Allow and select project**. Local approval is saved immediately and survives restarts. Remote deployments can preconfigure `ANALYST_ALLOWED_REFERENCE_ROOTS`.
4. Run the task, inspect its progress and integrity limitations, and open exported reports. **Stop current task** cancels the selected job and releases its worker resources; **Clear cache and profiles** also deletes saved website sessions.
5. Reopen completed Analyst reports from task history after a restart. History also works when JSON export is disabled. Scraper restores the last task after a page refresh while that host still retains the job.

If the live event connection drops, the workbench polls task status over HTTP. A failed submission restores the Run button and retains the input configuration. **Disable AI calls** also blocks new isolated repair preparations. Applying a prepared repair still requires review and confirmation of its exact revision.

### 3. Run a complete pipeline

Collect data, run selected skills, check integrity, and publish reports:

```bash
./scraper_agent/.venv/bin/analyst-agent pipeline \
  --url "https://books.toscrape.com/" \
  --skills executive_report,trend_analysis,forecast_prediction,chart_power,data_bug_doctor,ui_ux_designer,project_improver,slide_deck_builder \
  --scenario-metric price_num \
  --ref-project ./scraper_agent \
  --goal "Analyze pricing trends, create charts and presentation slides, design a UI prototype, and recommend improvements" \
  --max-pages 2
```

### 4. Run the test suites

```bash
# Web scraping, authentication, extraction, and browser regressions
./scraper_agent/.venv/bin/pytest scraper_agent/tests -v

# Analysis, pipeline integrity, HTTP access, and browser regressions
./scraper_agent/.venv/bin/pytest analyst_agent/tests -v

# Shared AI connections, process lifecycle, and browser integration
./scraper_agent/.venv/bin/pytest agent_ai/tests -v
```
