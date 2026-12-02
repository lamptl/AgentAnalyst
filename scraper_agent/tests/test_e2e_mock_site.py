import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.config.models import (
    AuthChallenge,
    AuthConfig,
    AuthMode,
    AuthResolution,
    CrawlJobRequest,
    CrawlParams,
    ExtractionConfig,
    JobStatus,
    PaginationConfig,
    PaginationMode,
)
from scraper_agent.config.settings import Settings
from scraper_agent.extractor.llm_extractor import LLMExtractionResult, LLMExtractor


class MockSiteHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        cookies = self.headers.get("Cookie", "")
        if self.path.startswith("/protected"):
            if "auth=ok" not in cookies:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(
                    b"""<html><body>
                    <form method="POST" action="/login">
                      <input type="text" name="username" />
                      <input type="password" name="password" />
                      <button type="submit">Login</button>
                    </form>
                    </body></html>"""
                )
                return

        page = "1"
        if "page=2" in self.path:
            page = "2"
        elif "page=3" in self.path:
            page = "3"

        next_link = f'<a rel="next" href="/protected?page={int(page) + 1}">Next</a>' if int(page) < 3 else ""
        html = f"""<html><body>
          <h1>Catalog Page {page}</h1>
          <div class="item"><span class="name">Item {page}A</span><span class="price">${int(page)*10}</span></div>
          <div class="item"><span class="name">Item {page}B</span><span class="price">${int(page)*10 + 5}</span></div>
          {next_link}
        </body></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def do_POST(self) -> None:
        if self.path == "/login":
            self.send_response(302)
            self.send_header("Set-Cookie", "auth=ok; Path=/")
            self.send_header("Location", "/protected?page=1")
            self.end_headers()


class FakeLLMExtractor(LLMExtractor):
    def __init__(self) -> None:
        pass

    async def infer_schema(self, prompt: str) -> Dict[str, Any]:
        return {"type": "object", "properties": {"items": {"type": "array"}}}

    async def extract(
        self,
        markdown: str,
        prompt: str,
        url: str,
        schema: Optional[Dict[str, Any]] = None,
        max_chunk_chars: int = 24000,
    ) -> LLMExtractionResult:
        items: List[Dict[str, Any]] = []
        for line in markdown.splitlines():
            if "Item " in line:
                parts = line.strip().split("$")
                if len(parts) == 2:
                    items.append({"name": parts[0].strip(), "price": f"${parts[1].strip()}"})
        return LLMExtractionResult(items=items, prompt_tokens=100, completion_tokens=50, cost_usd=0.0001)

    async def generate_css_selector_spec(
        self,
        html_snippet: str,
        prompt: str,
        sample_items: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        return {
            "base_selector": "div.item",
            "fields": [
                {"name": "name", "selector": "span.name", "attribute": "text"},
                {"name": "price", "selector": "span.price", "attribute": "text"},
            ],
        }


@pytest.mark.asyncio
async def test_e2e_auth_pagination_deterministic_and_report(tmp_path: Path):
    server = HTTPServer(("127.0.0.1", 0), MockSiteHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        settings = Settings(_env_file=None, data_dir=tmp_path / "data", output_dir=tmp_path / "outputs", allowed_networks=["127.0.0.0/8"], auto_resume_auth=False)
        auth_called = False

        async def mock_auth_cb(challenge: AuthChallenge) -> AuthResolution:
            nonlocal auth_called
            auth_called = True
            return AuthResolution(
                action="credentials",
                username="demo_user",
                password="demo_password",
                save_session=True,
            )

        agent = WebScrapingAgent(
            settings=settings,
            auth_callback=mock_auth_cb,
            llm_extractor=FakeLLMExtractor(),
        )

        req = CrawlJobRequest(
            urls=[f"http://127.0.0.1:{port}/protected?page=1"],
            auth=AuthConfig(mode=AuthMode.AUTO),
            pagination=PaginationConfig(mode=PaginationMode.AUTO),
            params=CrawlParams(
                max_pages=3,
                total_timeout_s=60,
                delay_between_pages_s=0.0,
                use_cache=False,
                capture_screenshots=True,
            ),
            extraction=ExtractionConfig(
                prompt="Extract item name and price",
                use_deterministic_cache=True,
            ),
            export_formats=["json", "csv", "markdown", "html"],
        )

        report = await agent.run(req, job_id="test_e2e_01")

        assert auth_called is True
        assert report.status == JobStatus.COMPLETED
        assert report.telemetry.pages_succeeded == 3
        assert len(report.items) == 6
        # Page 1 via LLM, Pages 2 & 3 via Deterministic CSS selector!
        assert report.telemetry.llm_calls == 1
        assert report.telemetry.deterministic_hits == 2

        # Every item must have mandatory _meta provenance
        for idx, item in enumerate(report.items, start=1):
            assert "_meta" in item
            meta = item["_meta"]
            assert meta["item_index"] == idx
            assert meta["page_index"] in (1, 2, 3)
            assert meta["source_url"].startswith(f"http://127.0.0.1:{port}/protected")
            assert meta["seed_url"] == f"http://127.0.0.1:{port}/protected?page=1"
            assert meta["domain"] == f"127.0.0.1:{port}"
            assert meta["extraction_method"] in ("llm", "deterministic")
            assert len(meta["content_hash"]) == 16

        for fmt in ("json", "csv", "markdown", "html"):
            assert fmt in report.exported_files
            assert Path(report.exported_files[fmt]).exists()

        import json
        saved_json = json.loads(Path(report.exported_files["json"]).read_text(encoding="utf-8"))
        assert saved_json["exported_files"]["json"] == report.exported_files["json"]
        assert saved_json["learned_css_selectors"] is not None
        assert saved_json["items"][0]["_meta"]["extraction_method"] == "llm"
        assert saved_json["items"][2]["_meta"]["extraction_method"] == "deterministic"
    finally:
        server.shutdown()


@pytest.mark.asyncio
async def test_e2e_zero_api_key_auto_fallback_markdown_only(monkeypatch, tmp_path: Path):
    from scraper_agent.config.models import ExtractionMode

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    server = HTTPServer(("127.0.0.1", 0), MockSiteHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        settings = Settings(
            _env_file=None,
            allowed_networks=["127.0.0.0/8"],
            data_dir=tmp_path / "data",
            output_dir=tmp_path / "outputs",
            gemini_api_key=None,
            openai_api_key=None,
            anthropic_api_key=None,
        )
        # No llm_extractor injected & no API keys -> AUTO must fallback cleanly to markdown_only
        agent = WebScrapingAgent(settings=settings)
        req = CrawlJobRequest(
            urls=[f"http://127.0.0.1:{port}/public?page=1"],
            auth=AuthConfig(mode=AuthMode.NONE),
            pagination=PaginationConfig(mode=PaginationMode.NONE),
            params=CrawlParams(max_pages=1, total_timeout_s=30, delay_between_pages_s=0.0, use_cache=False),
            extraction=ExtractionConfig(mode=ExtractionMode.AUTO),
            export_formats=["json"],
        )
        report = await agent.run(req, job_id="test_zero_key_md")
        assert report.status == JobStatus.COMPLETED
        assert len(report.items) == 1
        assert "Item 1A" in report.items[0]["markdown"]
        assert "_meta" in report.items[0]
        assert report.items[0]["_meta"]["extraction_method"] == "markdown_only"
        assert report.items[0]["_meta"]["source_url"] == f"http://127.0.0.1:{port}/public?page=1"
        assert report.items[0]["_meta"]["page_index"] == 1
        assert report.telemetry.llm_calls == 0
        assert report.telemetry.total_tokens == 0
        assert any("markdown_only" in w for w in report.warnings)
    finally:
        server.shutdown()


@pytest.mark.asyncio
async def test_e2e_css_only_mode(tmp_path: Path):
    from scraper_agent.config.models import ExtractionMode

    server = HTTPServer(("127.0.0.1", 0), MockSiteHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        settings = Settings(_env_file=None, data_dir=tmp_path / "data", output_dir=tmp_path / "outputs", allowed_networks=["127.0.0.0/8"])
        agent = WebScrapingAgent(settings=settings)
        req = CrawlJobRequest(
            urls=[f"http://127.0.0.1:{port}/public?page=1"],
            auth=AuthConfig(mode=AuthMode.NONE),
            pagination=PaginationConfig(mode=PaginationMode.NONE),
            params=CrawlParams(max_pages=1, total_timeout_s=30, delay_between_pages_s=0.0, use_cache=False),
            extraction=ExtractionConfig(
                mode=ExtractionMode.CSS,
                css_selectors={
                    "base_selector": "div.item",
                    "fields": [
                        {"name": "name", "selector": "span.name", "attribute": "text"},
                        {"name": "price", "selector": "span.price", "attribute": "text"},
                    ],
                },
            ),
            export_formats=["json"],
        )
        report = await agent.run(req, job_id="test_css_only")
        assert report.status == JobStatus.COMPLETED
        assert len(report.items) == 2
        assert report.items[0]["name"] == "Item 1A"
        assert report.items[0]["price"] == "$10"
        assert report.items[0]["_meta"]["extraction_method"] == "deterministic"
        assert report.items[0]["_meta"]["source_url"] == f"http://127.0.0.1:{port}/public?page=1"
        assert report.telemetry.llm_calls == 0
        assert report.telemetry.deterministic_hits == 1
    finally:
        server.shutdown()
