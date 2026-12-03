# AI connections

The Scraper and Analyst workbenches share Codex and Gemini account connections. You can sign in with ChatGPT or Google without setting an API key or model in either `.env` file.

## Connect

1. Install all workspace packages using the [root installation command](../README.md#1-install-the-packages). Install the official [Codex CLI](https://developers.openai.com/codex/cli) on the same machine and OS account that runs the host.
2. Start the workbench with `./scraper_agent/start.sh` or `./start_all.sh`.
3. Open **AI Connection**. An existing ChatGPT sign-in in Codex is detected; otherwise select **Sign in with ChatGPT** and complete the official browser login. If the browser blocks the new tab, use the displayed sign-in link.
4. Choose **Automatic (Codex default)** or a model returned by your account, then select **Use as primary AI**.

For **Gemini / Google**, run `./scraper_agent/.venv/bin/python agent_ai/scripts/install_google_runtime.py` from the workspace root. The installer downloads the official Antigravity native binary, verifies the release manifest's SHA-512 checksum, and installs it under `agent_ai/antigravity-runtime` without changing PATH or shell settings. Select **Gemini / Google**, then **Sign in with Google** if needed. Antigravity opens the browser; a validated sign-in link is also available when returned by the CLI. Complete authorization, select **Automatic (Gemini default)** or an offered model, and choose **Use as primary AI**. Sign-in requires a browser on the host. This integration currently targets macOS, Linux desktop, and WSL.

The backend uses Antigravity CLI's official [ACP interface](https://antigravity.google/docs/ide/extensions/acp), verified with CLI 1.5.18. Google stopped serving personal-account requests through Gemini CLI on June 18, 2026; the older Gemini CLI authentication page still describes a flow that is no longer usable for these accounts. See Google's [transition announcement](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/).

Antigravity manages credentials through its official account store, which may share sign-in across local Antigravity surfaces. The workbench does not read or copy tokens. Its settings live in `.agent_ai/google-user/.gemini/antigravity-cli/` in a checkout, independently of your global CLI settings. Connecting another Google account can affect Antigravity's shared local sign-in. Browser sessions for scraped websites remain separate.

The choice is shared by both workbenches, their CLI commands, and MCP tools. Reopen or refresh the other workbench to update its model picker. The selected account backend takes precedence over stale model fields from another account or API connection. Deterministic, Markdown, and CSS modes still perform their work without a model when explicitly selected.

**Disable AI calls** prevents new model requests without signing out either account. In-flight requests can finish. **Use existing API or local-model configuration** explicitly restores the previous `.env` provider behavior. Connection failures never trigger an automatic fallback to another account or an API provider.

## What uses the primary AI

- Request normalization in both workbenches, before a job starts when enabled.
- Analyst coordination, enrichment, trend analysis, improvement proposals, and LLM-enabled skills.
- Scraper schema inference, extraction, selector suggestions, and supported image extraction.
- The isolated repair worker uses the selected Codex or Gemini model. With Gemini, the host supplies bounded source context, verifies proposed edits against file hashes, and can request more context or retry after observed test failures. Group tests and final tests run independently. The Codex CLI remains required only as the offline OS sandbox for test commands; no Codex model is invoked by a Gemini repair. The workflow retains its source-denying test profile and revision-bound Apply confirmation.

Model calls return structured JSON to existing application tools. This connection does not provide an unrestricted chat agent or introduce new tool permissions. The existing pipeline still schedules scraping and skills, validates evidence, publishes reports, and requires explicit approval to apply a repair to the original project.

## Workbench languages and layout

Both workbenches offer **EN / VI** in the header. The choice is remembered in the browser and shared between the workbench ports on the same hostname. Labels, instructions, validation messages, and confirmation dialogs follow the selected language. User-entered requests, scraped records, AI-generated prose, and logs retain their original content.

In Analyst, start with **Website**, **Saved data**, or **Upload a file**, then enter your question. **Add website** adds a URL without opening a configuration dialog. **Collection settings** exposes extraction, sign-in, CSS selectors, and pagination patterns. **Customize analysis tools** and **More settings** keep optional controls available without crowding the main task. Storage cleanup is under **Storage and saved sessions**.

The two workbenches share one local stylesheet and ship prebuilt utility CSS. Tailwind's CDN is no longer needed at runtime. To rebuild styles after changing utility classes:

```bash
npm ci --prefix agent_ai/ui
npm run build --prefix agent_ai/ui
```

The same development dependencies include axe-core for browser accessibility tests. With those installed, `agent_ai/tests/test_workbench_usability.py` checks both languages, keyboard operation, responsive layouts, and automated accessibility. `AGENT_UI_AXE_PATH` can point to another local `axe.min.js` installation.

## Normalize requests before running

Both workbenches include **Let AI clarify my request**, enabled by default when an AI model is configured. **Review with AI** prepares the goal and extraction instructions in their original language, displays the clarified request, and retains the original text under **Original request**. AI also considers which additional available skills support the clarified task and recommends matching skills (`recommended_skills`) and requested parameters (`recommended_params`: `scenario_metric`, `export_formats`, `max_pages`, `max_items`). The preview lists **Recommended skills** by name. Select **Apply** to update the prompts, add those skills alongside your existing selections, and apply the suggested parameters. Reviewing alone leaves the form unchanged, and running with AI review enabled waits until you apply the preview. You can inspect assumptions and parameters under **What AI clarified**, edit the form, or choose **Restore original** (which restores prompts, skills, export formats, and limits). If AI asks questions, answer them directly in the form and select **Add answers to my request**, then review again. Running an unchanged applied preview reuses it instead of making another normalization call.

Normalization uses the selected account or configured API/local model and does not switch providers on failure. It sends only the goal, extraction instructions, source URLs, selected/available skill IDs, current numeric limits/metric, execution mode, model selection, and the browser's date/timezone. It does not send saved website credentials, local file contents, or reference-project contents. Each new normalization uses the selected AI's allowance; normalization usage is returned separately from job usage.

If the AI fails or requires a critical clarification, no job starts and the original inputs stay editable. Update the request and retry, or uncheck normalization to run the request as written. Deterministic analysis, Markdown extraction, and CSS extraction skip this step. Normalization never recommends `isolated_bugfix` unless the user explicitly asks to repair repository source code, and it never fabricates unsupported capabilities or permissions.

The local-only `POST /api/ai/normalize` endpoint is also available to integrations. It prepares prompts without creating a job; direct CLI/MCP and `/api/jobs` calls retain their existing behavior. Example body:

```json
{
  "workbench": "analyst",
  "goal": "Thống kê đuôi 2 số và 3 số của kết quả Bến Tre trong hai tháng",
  "extraction_prompts": ["Lấy đầy đủ kết quả Bến Tre trong khoảng ngày đã chọn"],
  "urls": ["https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/"],
  "selected_skills": ["executive_report", "trend_analysis"],
  "available_skills": ["executive_report", "trend_analysis", "chart_power", "slide_deck_builder", "data_bug_doctor"],
  "timezone": "Asia/Ho_Chi_Minh",
  "reference_date": "2026-12-01"
}
```

The response contains `normalized_goal`, `normalized_extraction_prompts` in the input order, `recommended_skills`, `recommended_params`, `assumptions`, `warnings`, `questions`, `ready`, original prompts, the selected `model`, date/timezone, and token usage. Only pass the normalized prompts into a job when `ready` is true. URLs, authentication configuration, and reference-project permissions always remain under explicit user control.

## Credentials, usage, and access

The official [Codex App Server](https://developers.openai.com/codex/app-server) manages account status, browser login, and the available model list over a private stdio channel. Inference uses [ephemeral `codex exec`](https://developers.openai.com/codex/noninteractive) with the saved ChatGPT login and user-configured tools disabled. Its explicit permission profile denies subprocess filesystem access outside a read-only temporary working directory and disables subprocess networking. Account access tokens and API keys are not returned to the browser or stored in workbench preferences.

Codex calls consume the signed-in account's usage allowance. Model-reported tokens are included when available. USD totals exclude subscription usage and are not a subscription cost estimate. Quota, authentication, malformed response, timeout, and oversized-output errors are surfaced without copying raw provider logs. Cancellation terminates the owned worker processes.

Gemini uses Google sign-in through Antigravity CLI and consumes the account's Antigravity allowance. The CLI owns token handling and credential persistence; the web UI receives only connection status, offered models, and a validated Google/Antigravity authorization URL. JSON inference runs in an empty temporary workspace with a dedicated `workbench-json` agent whose tool list is empty. Private settings enforce strict permissions and deny file, command, web, and MCP actions; unsolicited client file/terminal/permission requests are refused. API keys are excluded from the worker environment. Authentication/session setup is serialized for the private settings profile; inference requests may then run independently. Cancellation or timeout closes owned processes and releases profile locks. Gemini token counts come from ACP usage responses; USD totals exclude account-plan usage. Antigravity auto-update and extra AI-credit spending are disabled for these runs.

Host AI account endpoints and account-backed HTTP jobs are restricted to loopback clients behind the workbench's existing session, Host, and Origin checks. They are intended for a trusted local desktop, not a multi-user remote login service. Browser authentication for a scraped website remains independent of AI account login.

Codex and Gemini account connections are integrated. Claude account sign-in cannot be offered by a third-party product without Anthropic's prior approval; see the [Agent SDK authentication requirements](https://code.claude.com/docs/en/agent-sdk/overview).

## Stored configuration

Only the provider and model preference are saved. In a source checkout the shared file is `.agent_ai/connection.json` at the workspace root (Git-ignored). Outside a checkout it defaults to `$XDG_CONFIG_HOME/agent-workbench/connection.json` or `~/.config/agent-workbench/connection.json`.

Optional server-owned settings:

| Variable | Purpose |
| --- | --- |
| `AGENT_AI_CONFIG_DIR` | Override the shared preference directory. Use the same path for both workbenches. |
| `AGENT_AI_CODEX_BIN` | Override the executable path. Otherwise use `codex` from PATH or the installed Codex VS Code extension. |
| `AGENT_AI_GOOGLE_BIN` | Override the Antigravity executable. Otherwise use the checksum-verified project runtime or `agy` from PATH. `AGENT_AI_GEMINI_BIN` is accepted as an alias. |

These variables are deployment overrides; users do not need them for a normal local checkout. Selecting a model in the UI updates the preference file atomically with private file permissions. Restarting the host preserves the selection. A damaged preference file disables AI rather than silently enabling another provider.

## Local HTTP endpoints

- `GET /api/ai/connection?provider=gemini`: projected account status, model list, pending login, and primary selection. Omit the provider to inspect the current account backend (or Codex when none is selected).
- `POST /api/ai/login`: start the official browser flow with `{ "provider": "gemini" }` or `{ "provider": "codex" }`.
- `POST /api/ai/login/cancel`: cancel a pending sign-in for the specified provider.
- `POST /api/ai/primary`: save `{ "provider": "gemini", "model": null }` or `codex` (Automatic), a returned model ID, `none`, or `legacy`.

## Verification

```bash
./scraper_agent/.venv/bin/pytest agent_ai/tests scraper_agent/tests analyst_agent/tests -q
```

The connection suite uses a fake CLI and mocked browser endpoints, without consuming model quota. A separate manual smoke check can use a small JSON inference with the real saved account.
