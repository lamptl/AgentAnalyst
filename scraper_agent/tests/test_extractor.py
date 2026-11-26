from scraper_agent.crawler.cache import CrawlCache
from scraper_agent.extractor.deterministic import DeterministicExtractor
from scraper_agent.extractor.judge import DataQualityJudge
from scraper_agent.extractor.llm_extractor import deduplicate_items, summarize_llm_error
from scraper_agent.extractor.markdown import html_to_clean_markdown


SAMPLE_HTML = """
<html>
  <head><script>console.log('noise')</script><style>.x{}</style></head>
  <body>
    <nav><a href="/">Home</a></nav>
    <div class="product-list">
      <div class="card">
        <h2 class="title">Book One</h2>
        <span class="price">$10</span>
        <a class="link" href="/book-1">View</a>
      </div>
      <div class="card">
        <h2 class="title">Book Two</h2>
        <span class="price">$20</span>
        <a class="link" href="/book-2">View</a>
      </div>
    </div>
  </body>
</html>
"""


def test_markdown_conversion():
    md = html_to_clean_markdown(SAMPLE_HTML)
    assert "Book One" in md
    assert "console.log" not in md


def test_deterministic_extractor():
    spec = {
        "base_selector": "div.card",
        "fields": [
            {"name": "title", "selector": "h2.title", "attribute": "text"},
            {"name": "price", "selector": "span.price", "attribute": "text"},
            {"name": "url", "selector": "a.link", "attribute": "href"},
        ],
    }
    items = DeterministicExtractor.extract(SAMPLE_HTML, spec)
    assert len(items) == 2
    assert items[0] == {"title": "Book One", "price": "$10", "url": "/book-1"}


def test_quality_judge():
    warnings = DataQualityJudge.evaluate_page("<html><body>Access Denied</body></html>", [], "https://x.com")
    assert any("bot-block" in w for w in warnings)


def test_deduplicate_items():
    items = [
        {"name": "A", "price": "$10"},
        {"price": "$10", "name": "A"},
        {"name": "B", "price": "$20"},
    ]
    deduped = deduplicate_items(items)
    assert deduped == [{"name": "A", "price": "$10"}, {"name": "B", "price": "$20"}]


def test_selector_cache_pattern_key():
    k1 = CrawlCache._pattern_key("https://example.com/list?type=books&page=1", "extract")
    k2 = CrawlCache._pattern_key("https://example.com/list?type=books&page=2", "extract")
    k3 = CrawlCache._pattern_key("https://example.com/list?type=authors&page=1", "extract")
    assert k1 == k2
    assert k1 != k3


def test_summarize_llm_error():
    e_quota = Exception("429 RESOURCE_EXHAUSTED: exceeded your current quota per day")
    assert "quota" in summarize_llm_error(e_quota, "gemini/gemini-2.5-flash").lower()
    e_503 = Exception("503 Service Unavailable: experiencing high demand")
    assert "overloaded" in summarize_llm_error(e_503, "gemini/gemini-2.5-flash").lower()
    e_404 = Exception("404 NOT_FOUND: model no longer available")
    assert "not found" in summarize_llm_error(e_404, "gemini/gemini-2.5-flash").lower()


def test_has_llm_credentials(monkeypatch, tmp_path):
    from scraper_agent.config.settings import Settings

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    s = Settings(
        _env_file=None,
        data_dir=tmp_path / "d",
        output_dir=tmp_path / "o",
        gemini_api_key=None,
        openai_api_key=None,
        anthropic_api_key=None,
    )
    assert s.has_llm_credentials("gemini/gemini-2.5-flash") is False
    assert s.has_llm_credentials("ollama/qwen2.5") is True
    assert s.resolve_default_model() is None
    assert s.resolve_default_extraction_mode() == "markdown_only"

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    s_openai = Settings(_env_file=None, data_dir=tmp_path / "d", output_dir=tmp_path / "o")
    assert s_openai.has_llm_credentials("openai/gpt-4o-mini") is True
    assert s_openai.resolve_default_model() == "openai/gpt-4o-mini"
    assert s_openai.resolve_default_extraction_mode() == "auto"
