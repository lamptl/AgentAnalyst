import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_ai.jobs import stream_job_messages


@pytest.mark.asyncio
async def test_closed_browser_releases_idle_job_stream():
    class Socket:
        async def receive(self):
            return {'type': 'websocket.disconnect'}
    queue = asyncio.Queue()
    assert [message async for message in stream_job_messages(Socket(), queue)] == []
    assert len(queue._getters) == 0


@pytest.mark.asyncio
async def test_terminal_event_cancels_pending_receive():
    released = asyncio.Event()
    class Socket:
        async def receive(self):
            try:
                await asyncio.Event().wait()
            finally:
                released.set()
    queue = asyncio.Queue()
    queue.put_nowait({'type': 'completed'})
    assert [message async for message in stream_job_messages(Socket(), queue)] == [{'type': 'completed'}]
    assert released.is_set()


def test_launcher_stops_and_reaps_other_host_on_startup_failure(tmp_path):
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / 'start_all.sh', tmp_path / 'start_all.sh')
    (tmp_path / 'scraper_agent').mkdir()
    (tmp_path / 'analyst_agent').mkdir()
    binary_dir = tmp_path / '.venv' / 'bin'
    binary_dir.mkdir(parents=True)
    stopped = tmp_path / 'stopped'
    child_pid = tmp_path / 'child.pid'
    waiting = binary_dir / 'analyst-agent'
    waiting.write_text(f'''#!{sys.executable}
import os, signal, time
from pathlib import Path
Path({str(child_pid)!r}).write_text(str(os.getpid()))
def stop(*args):
    Path({str(stopped)!r}).write_text('stopped')
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
while True: time.sleep(.05)
''')
    failing = binary_dir / 'scraper-agent'
    failing.write_text(f'''#!{sys.executable}
import time
from pathlib import Path
for _ in range(100):
    if Path({str(child_pid)!r}).exists(): break
    time.sleep(.01)
raise SystemExit(7)
''')
    waiting.chmod(0o755)
    failing.chmod(0o755)
    result = subprocess.run(['bash', str(tmp_path / 'start_all.sh')], capture_output=True, text=True, timeout=5)
    assert result.returncode == 7
    assert stopped.read_text() == 'stopped'
    import os
    with pytest.raises(ProcessLookupError):
        os.kill(int(child_pid.read_text()), 0)
