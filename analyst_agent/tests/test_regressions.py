from __future__ import annotations

import asyncio
import json
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import (
    ActionItem, AnalysisMode, AnalysisRequest, EvidenceRef, PipelineTaskRequest,
    SkillOutputResult, TaskStepStatus, TrendFinding,
)
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.pipeline import TaskManagerAgent
from analyst_agent.specialists.llm_client import LLMCallResult
from analyst_agent.verifier.judge import GroundingVerifierAgent


@pytest.fixture
def settings(tmp_path):
    return AnalystSettings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs',
                           scraper_output_dir=tmp_path / 'scrapes')


@pytest.fixture
def source(tmp_path):
    path = tmp_path / 'records.json'
    path.write_text(json.dumps([
        {'name': 'Alpha', 'price': '$10.00', 'sales': 10, 'url': 'https://alpha.example/product'},
        {'name': 'Beta', 'price': '$20.00', 'url': 'https://beta.example/product'},
    ]))
    return path


def request(source, **kwargs):
    return AnalysisRequest(data_sources=[str(source)], mode=AnalysisMode.DETERMINISTIC_ONLY,
                           skills=['executive_report'], **kwargs)


@pytest.mark.parametrize(('raw', 'expected'), [
    ('4.85/5', 4.85), ('4,85/5', 4.85), ('4.8/5', 4.8), ('6/5', None),
    ('1.234,56 EUR', 1234.56), ('$1,299.50', 1299.5), ('22.990.000đ', 22990000),
    ('1.5k views', 1500), ('2,4M', 2400000), ('85%', 85), ('-12.50', -12.5),
    ('1 234,56 EUR', 1234.56), ('10-20', None), ('NaN', None), (float('inf'), None),
])
def test_metric_parser_preserves_scale(raw, expected):
    assert RefineryBufferAgent.parse_number(raw) == expected


def test_explicit_locale_disambiguates_three_decimal_digits():
    assert RefineryBufferAgent.parse_number('4.855', locale='en_US') == 4.855
    assert RefineryBufferAgent.parse_number('4.855', locale='vi_VN') == 4855


def findings(source):
    items, summary = RefineryBufferAgent().refine_and_summarize([str(source)])
    ref = EvidenceRef(item_index=1, source_url=items[0]['_meta']['source_url'])
    trend = TrendFinding(title='Price profile', description='Price data', evidence=[ref], metric_field='price_num',
                         metric_support='mean=15, min=10, max=20')
    action = ActionItem(title='Review data', rationale='Based on data', proposed_action='Review', evidence=[ref])
    return items, summary, trend, action


@pytest.mark.parametrize('mutation', ['url', 'hash', 'snippet', 'metric'])
def test_verifier_rejects_false_grounding(source, mutation):
    items, summary, trend, action = findings(source)
    assert GroundingVerifierAgent.verify(items, summary, [trend], [], [action]).passed
    if mutation == 'url':
        trend.evidence[0].source_url = items[1]['_meta']['source_url']
    elif mutation == 'hash':
        trend.evidence[0].content_hash = 'fabricated'
    elif mutation == 'snippet':
        trend.evidence[0].snippet = 'unsupported source excerpt'
    else:
        trend.metric_support = 'mean=999999'
    checked = GroundingVerifierAgent.verify(items, summary, [trend], [], [action])
    assert not checked.passed
    assert checked.score < 100


class ReviewLLM:
    model = 'fake/review'

    def __init__(self, behavior='fabricate'):
        self.behavior = behavior
        self.trend_calls = 0

    async def complete_json(self, system_prompt, user_prompt, **kwargs):
        if self.behavior == 'fail':
            raise RuntimeError('provider failed')
        if 'Stage 3A' in system_prompt:
            self.trend_calls += 1
            return LLMCallResult(data={'trends': [{
                'title': 'Invented trend', 'description': 'mean=999999', 'metric_support': 'mean=999999',
                'evidence': [{'item_index': 999, 'source_url': 'https://fabricated.invalid'}],
            }]}, prompt_tokens=5, completion_tokens=3)
        if 'Data Processing Skill Agent' in system_prompt:
            return LLMCallResult(data={'summary': 'Unsupported conclusion',
                                      'markdown_content': 'Claim [Item #999](https://fabricated.invalid)'})
        return LLMCallResult(data={})


@pytest.mark.asyncio
async def test_llm_cannot_launder_evidence_or_skip_final_skill_checks(settings, source):
    llm = ReviewLLM()
    report = await DataAnalystAgent(settings=settings, llm_client=llm).run(AnalysisRequest(
        data_sources=[str(source)], skills=['executive_report'], mode=AnalysisMode.LLM,
        max_self_healing_rounds=1, enable_batch_enrichment=False,
    ))
    assert report.status == 'completed_with_warnings'
    assert not report.verification.passed
    assert report.trends[0].evidence[0].item_index == 999
    assert report.trends[0].evidence[0].source_url == 'https://fabricated.invalid'
    assert report.verification.metric_errors
    assert llm.trend_calls == 2
    skill = report.skill_results['executive_report']
    assert 'https://fabricated.invalid' not in skill.markdown_content
    assert skill.verification_errors
    persisted = json.loads(Path(report.exported_files['json']).read_text())
    assert not persisted['verification']['passed']
    assert persisted['warnings']
    assert 'meaning is not verified' in Path(report.exported_files['html']).read_text()


@pytest.mark.asyncio
async def test_provider_failure_discloses_fallback(settings, source):
    report = await DataAnalystAgent(settings=settings, llm_client=ReviewLLM('fail')).run(
        AnalysisRequest(data_sources=[str(source)], mode=AnalysisMode.LLM,
                        skills=['executive_report'], enable_batch_enrichment=False))
    assert report.status == 'completed_with_warnings'
    assert report.effective_mode == 'deterministic_only'
    assert report.llm_model is None
    assert any('fallback' in warning for warning in report.warnings)
    assert report.verification.passed


@pytest.mark.asyncio
async def test_explicit_llm_requires_credentials(settings, source):
    with pytest.raises(ValueError, match='requires credentials'):
        await DataAnalystAgent(settings=settings).run(AnalysisRequest(data_sources=[str(source)], mode=AnalysisMode.LLM))


@pytest.mark.asyncio
async def test_rescrape_reprofiles_values_stats_hash_and_provenance(settings, tmp_path):
    path = tmp_path / 'sparse.json'
    path.write_text(json.dumps([{'price': '$10', '_meta': {'source_url': 'https://example.com/original'}}]))
    before, _ = RefineryBufferAgent().refine_and_summarize([str(path)])
    async def scrape(url):
        return {'price': '$100', '_meta': {'source_url': 'https://example.com/detail'}}
    report = await DataAnalystAgent(settings=settings, rescrape_callback=scrape).run(request(path, enable_deep_rescrape=True))
    row = report.enriched_items[0]
    assert row['price_num'] == 100
    assert report.buffer_summary.numeric_stats['price_num'].mean == 100
    assert row['_meta']['content_hash'] != before[0]['_meta']['content_hash']
    assert row['_meta']['enrichment_history'][0]['previous_values']['price'] == '$10'
    assert row['_meta']['source_url'] == 'https://example.com/detail'
    assert 'https://example.com/detail' in report.buffer_summary.url_index
    assert report.verification.passed


@pytest.mark.asyncio
async def test_jsonl_rejects_empty_results_and_discloses_partial_ingestion(settings, tmp_path):
    path = tmp_path / 'data.jsonl'
    path.write_text('{invalid}\n')
    with pytest.raises(ValueError, match='No usable records'):
        await DataAnalystAgent(settings=settings).run(request(path))
    path.write_text('{invalid}\n' + json.dumps({'name': 'Valid', 'price': 12}) + '\n[1,2]\n')
    report = await DataAnalystAgent(settings=settings).run(request(path))
    assert report.status == 'completed_with_warnings'
    assert report.buffer_summary.rejected_records_count == 2
    assert len(report.enriched_items) == 1
    assert any('line 1 rejected' in warning for warning in report.warnings)


@pytest.mark.asyncio
async def test_data_doctor_records_imputation_without_changing_source(settings, source):
    req = request(source)
    req.skills = ['data_bug_doctor']
    report = await DataAnalystAgent(settings=settings).run(req)
    skill = report.skill_results['data_bug_doctor']
    repaired = json.loads(Path(skill.artifact_files['repaired_data_json']).read_text())
    assert skill.structured_data['issues_count'] == 1
    assert repaired['repaired_count'] == 1
    assert repaired['items'][1]['sales'] == 10
    repair = repaired['items'][1]['_meta']['repairs'][0]
    assert repair['original_present'] is False
    assert repair['observed'] is False
    assert 'sales' not in report.enriched_items[1]
    assert '_meta' not in repair


@pytest.mark.asyncio
async def test_scenarios_require_explicit_metric_and_never_invent_probabilities(settings, source):
    req = request(source)
    req.skills = ['forecast_prediction']
    report = await DataAnalystAgent(settings=settings).run(req)
    assert report.skill_results['forecast_prediction'].structured_data['scenarios'] == []
    assert report.status == 'completed_with_warnings'
    req.scenario_metric = 'price_num'
    report = await DataAnalystAgent(settings=settings).run(req)
    data = report.skill_results['forecast_prediction'].structured_data
    assert data['predictive'] is False
    assert len(data['scenarios']) == 3
    assert all('probability' not in scenario for scenario in data['scenarios'])
    assert [scenario['value'] for scenario in data['scenarios']] == [12.5, 15, 17.5]
    req.scenario_metric = 'id'
    report = await DataAnalystAgent(settings=settings).run(req)
    assert report.skill_results['forecast_prediction'].structured_data['scenarios'] == []


class ScriptCapture(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script = False
        self.scripts = []
    def handle_starttag(self, tag, attrs):
        self.in_script = tag == 'script'
    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_script = False
    def handle_data(self, data):
        if self.in_script:
            self.scripts.append(data)


@pytest.mark.asyncio
async def test_untrusted_data_cannot_break_out_of_html_script(settings, tmp_path):
    payload = '</script><script>window.__pwned=1</script>'
    path = tmp_path / 'xss.json'
    path.write_text(json.dumps([{'name': payload, 'price' + payload: 12, 'url': 'javascript:alert(1)'}]))
    req = request(path)
    req.skills = ['chart_power', 'ui_ux_designer']
    report = await DataAnalystAgent(settings=settings).run(req)
    for artifact in ('charts_dashboard_html', 'ui_prototype_html'):
        html = Path(report.exported_files[artifact]).read_text()
        parsed = ScriptCapture()
        parsed.feed(html)
        assert 'window.__pwned=1' not in parsed.scripts
        assert payload not in html
        assert '\\u003c/script' in html
    html = Path(report.exported_files['html']).read_text()
    assert 'href="javascript:' not in html


class BrokenScraper:
    async def run(self, *args, **kwargs):
        raise RuntimeError('simulated scraping failure')


@pytest.mark.asyncio
async def test_partial_scrape_failure_is_visible_in_report_and_manifest(settings, source):
    result = await TaskManagerAgent(settings=settings, scraper_agent_instance=BrokenScraper()).run_task(
        PipelineTaskRequest(urls=['https://example.com'], existing_data_sources=[str(source)],
                            mode=AnalysisMode.DETERMINISTIC_ONLY, skills=['executive_report']))
    assert result.status == 'completed_with_warnings'
    assert result.steps[0].status == TaskStepStatus.FAILED
    assert result.errors
    assert result.analysis_report.warnings
    assert json.loads(Path(result.manifest_path).read_text())['status'] == 'completed_with_warnings'
    persisted = json.loads(Path(result.analysis_report.exported_files['json']).read_text())
    assert persisted['status'] == 'completed_with_warnings'


@pytest.mark.asyncio
async def test_analysis_failure_returns_failed_pipeline_result(settings, tmp_path):
    path = tmp_path / 'bad.jsonl'
    path.write_text('invalid\n')
    result = await TaskManagerAgent(settings=settings).run_task(PipelineTaskRequest(
        existing_data_sources=[str(path)], mode=AnalysisMode.DETERMINISTIC_ONLY))
    assert result.status == 'failed'
    assert result.steps[1].status == TaskStepStatus.FAILED
    assert all(step.status != TaskStepStatus.RUNNING for step in result.steps)
    assert result.analysis_report is None


@pytest.mark.asyncio
async def test_http_sessions_origins_paths_uploads_and_artifact_isolation(settings, source, tmp_path, monkeypatch):
    from analyst_agent import api
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'JOBS', {})
    settings.ensure_dirs()
    from fastapi.staticfiles import StaticFiles
    for mount in api.app.routes:
        if getattr(mount, 'name', None) == 'outputs':
            monkeypatch.setattr(mount, 'app', StaticFiles(directory=str(settings.output_dir)))
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as client:
        assert (await client.get('/api/jobs')).status_code == 401
        assert (await client.get('/')).status_code == 200
        assert 'HttpOnly' in (await client.get('/')).headers['set-cookie']
        assert (await client.get('/api/jobs')).status_code == 200
        assert (await client.get('/api/jobs', headers={'Origin': 'http://evil.invalid'})).status_code == 403
        assert (await client.get('/api/jobs', headers={'Host': 'evil.invalid'})).status_code == 403
        # Even an authenticated browser cannot ask the service to read arbitrary files.
        assert (await client.post('/api/jobs', json={'data_sources': [str(source)]})).status_code == 403
        assert (await client.get('/api/fs/browse', params={'path': str(tmp_path)})).status_code == 403
        upload = await client.post('/api/sources/upload', json={'filename': 'safe.json', 'content': source.read_text()})
        assert upload.status_code == 200
        saved = upload.json()['saved_path']
        response = await client.post('/api/jobs', json={'data_sources': [saved], 'mode': 'deterministic_only', 'skills': ['executive_report']})
        assert response.status_code == 200
        job_id = response.json()['job_id']
        for _ in range(100):
            await asyncio.sleep(0)
            job = (await client.get('/api/jobs/' + job_id)).json()
            if job['status'] not in ('pending', 'running'):
                break
        assert job['status'] == 'completed'
        artifact = await client.get(job['report']['exported_urls']['html'])
        assert artifact.status_code == 200
        assert 'sandbox allow-scripts' in artifact.headers['content-security-policy']
        assert "connect-src 'none'" in artifact.headers['content-security-policy']
        assert 'allow-same-origin' not in artifact.headers['content-security-policy']
        uploads = settings.data_dir / 'uploads'
        link = uploads / 'escape.txt'
        link.symlink_to(source)
        assert (await client.post('/api/jobs', json={'data_sources': [str(link)]})).status_code == 403
        assert (await client.post('/api/sources/upload', json={'filename': 'evil.html', 'content': 'x'})).status_code == 400
        settings.max_upload_bytes = 2
        assert (await client.post('/api/sources/upload', json={'filename': 'big.txt', 'content': '123'})).status_code == 413


@pytest.mark.asyncio
async def test_remote_access_requires_explicit_credentials(settings, monkeypatch):
    from analyst_agent import api
    monkeypatch.setattr(api, 'settings', settings)
    settings.allowed_hosts = ['workbench.example']
    transport = httpx.ASGITransport(app=api.app, client=('192.0.2.10', 1234))
    async with httpx.AsyncClient(transport=transport, base_url='http://workbench.example') as client:
        assert (await client.get('/')).status_code == 403
        settings.api_token = SecretStr('review-test-token')
        assert (await client.get('/')).status_code == 401
        assert (await client.get('/api/jobs', headers={'Authorization': 'Bearer wrong'})).status_code == 401
        assert (await client.get('/api/jobs', headers={'Authorization': 'Bearer review-test-token'})).status_code == 200
        response = await client.get('/', auth=('analyst', 'review-test-token'))
        assert response.status_code == 200
        assert (await client.get('/api/jobs')).status_code == 200


def test_source_hash_ignores_untrusted_supplied_hash(tmp_path):
    path = tmp_path / 'numeric.json'
    path.write_text(json.dumps([{'price_num': 10, '_meta': {'content_hash': 'same'}},
                                {'price_num': 20, '_meta': {'content_hash': 'same'}}]))
    items, summary = RefineryBufferAgent().refine_and_summarize([str(path)])
    assert len(items) == 2
    assert summary.numeric_stats['price_num'].mean == 15


@pytest.mark.asyncio
async def test_unknown_skill_and_path_traversal_ids_are_rejected(settings, source):
    with pytest.raises(ValueError, match='analysis_id'):
        await DataAnalystAgent(settings=settings).run(request(source), analysis_id='../escape')
    req = request(source)
    req.skills = ['does_not_exist']
    with pytest.raises(ValueError, match='Unknown skill'):
        await DataAnalystAgent(settings=settings).run(req)


def test_websocket_uses_same_session_and_origin_boundaries(settings, monkeypatch):
    from analyst_agent import api
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setattr(api, 'settings', settings)
    settings.api_token = SecretStr('websocket-test-token')
    with TestClient(api.app, base_url='http://127.0.0.1') as client:
        with pytest.raises(WebSocketDisconnect) as denied:
            with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent'):
                pass
        assert denied.value.code == 1008
        assert client.get('/', auth=('analyst', 'websocket-test-token')).status_code == 200
        with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent', headers={'Origin': 'http://127.0.0.1'}) as ws:
            assert ws.receive_json()['type'] == 'error'
        with pytest.raises(WebSocketDisconnect) as denied:
            with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent', headers={'Origin': 'http://evil.invalid'}):
                pass
        assert denied.value.code == 1008


@pytest.mark.asyncio
async def test_data_doctor_does_not_invent_text_or_repair_outliers(settings, tmp_path):
    path = tmp_path / 'outliers.json'
    path.write_text(json.dumps([{'name': str(i), 'amount': 100 if i == 5 else 1, 'note': None} for i in range(6)]))
    req = request(path)
    req.skills = ['data_bug_doctor']
    report = await DataAnalystAgent(settings=settings).run(req)
    result = report.skill_results['data_bug_doctor']
    repaired = json.loads(Path(result.artifact_files['repaired_data_json']).read_text())
    assert repaired['repaired_count'] == 0
    assert all(row['note'] is None for row in repaired['items'])
    assert repaired['items'][5]['amount'] == 100
    assert any(issue['issue_type'] == 'outlier' for issue in repaired['issues'])
    assert all('verified against source' not in issue['repair_action'] for issue in repaired['issues'])
    assert report.buffer_summary.field_coverage['note'] == 0


@pytest.mark.asyncio
async def test_publish_failure_is_attributed_to_publish_step(settings, source, monkeypatch):
    from analyst_agent.reporter.publisher import ReportPublisher
    def fail(*args, **kwargs):
        raise OSError('simulated disk failure')
    monkeypatch.setattr(ReportPublisher, 'publish', fail)
    result = await TaskManagerAgent(settings=settings).run_task(PipelineTaskRequest(
        existing_data_sources=[str(source)], mode=AnalysisMode.DETERMINISTIC_ONLY, skills=['executive_report']))
    assert result.status == 'failed'
    assert result.steps[5].status == TaskStepStatus.FAILED
    assert 'disk failure' in result.steps[5].summary
    assert all(step.status != TaskStepStatus.RUNNING for step in result.steps)


@pytest.mark.asyncio
async def test_reference_projects_require_separate_approval(settings, source, tmp_path, monkeypatch):
    from analyst_agent import api
    from analyst_agent.coordinator.ref_loader import ReferenceProjectLoader
    monkeypatch.setattr(api, 'settings', settings)
    settings.allowed_source_roots = [tmp_path]
    project = tmp_path / 'project'
    project.mkdir()
    secret = tmp_path / 'private.txt'
    secret.write_text('PRIVATE_REFERENCE_PROBE')
    (project / 'README.md').symlink_to(secret)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        await client.get('/')
        response = await client.post('/api/jobs', json={
            'data_sources': [str(source)], 'reference_project_path': str(project), 'mode': 'deterministic_only'})
        assert response.status_code == 403
        settings.allowed_reference_roots = [project]
        assert api._source_path(str(project), reference=True) == str(project.resolve())
        with pytest.raises(HTTPException) as rejected:
            api._source_path(str(project / 'README.md'), reference=True)
        assert rejected.value.status_code == 403
    context = ReferenceProjectLoader.load(str(project))
    assert 'PRIVATE_REFERENCE_PROBE' not in json.dumps(context.model_dump())
