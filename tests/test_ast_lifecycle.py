"""AST concurrency slots remain occupied until cancelled processes are stopped."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from server.manager import Manager
from server.routers import ast
from server.settings import settings


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["modules", "module", "code"])
async def test_ast_cancellation_holds_slot_until_process_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, endpoint: str
) -> None:
    binary = tmp_path / "ast-export"
    binary.touch()
    monkeypatch.setattr(settings, "ast_export_bin", binary)
    monkeypatch.setattr(settings, "ast_export_project_dir", tmp_path)
    monkeypatch.setattr(settings, "project_dir", tmp_path)

    manager = Manager(max_ast_jobs=1)
    started = [asyncio.Event(), asyncio.Event()]
    cleanup_started = asyncio.Event()
    finish_cleanup = asyncio.Event()
    processes: list[Mock] = []

    async def create_process(*_args: object, **kwargs: object) -> Mock:
        if endpoint != "code":
            assert kwargs["start_new_session"] is True
        index = len(processes)
        process = Mock(spec=asyncio.subprocess.Process)

        async def communicate() -> tuple[bytes, bytes]:
            started[index].set()
            await asyncio.Event().wait()
            return b"", b""

        process.communicate = AsyncMock(side_effect=communicate)
        processes.append(process)
        return process

    async def stop_process(process: Mock, **kwargs: object) -> None:
        assert kwargs["use_process_group"] is True
        cleanup_started.set()
        await finish_cleanup.wait()
        process.returncode = -15

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    stop = AsyncMock(side_effect=stop_process)
    monkeypatch.setattr(ast, "kill_process_safely", stop)

    async def export() -> None:
        if endpoint == "modules":
            await ast.ast_modules(
                ast.AstModuleRequest(modules=["Lean"]), manager, ""
            )
        elif endpoint == "module":
            await ast.ast_module("Lean", True, 60, manager, "")
        else:
            await ast.ast_from_code(
                ast.AstCodeRequest(code="#check Nat"), manager, ""
            )

    first = asyncio.create_task(export())
    tasks = [first]
    try:
        await asyncio.wait_for(started[0].wait(), timeout=1)
        second = asyncio.create_task(export())
        tasks.append(second)
        await asyncio.sleep(0)
        assert len(processes) == 1

        first.cancel()
        await asyncio.wait_for(cleanup_started.wait(), timeout=1)
        assert not first.done()
        assert len(processes) == 1

        finish_cleanup.set()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert processes[0].returncode == -15

        await asyncio.wait_for(started[1].wait(), timeout=1)
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
        assert processes[1].returncode == -15
        assert stop.await_count == 2
        assert not manager.ast_semaphore.locked()
    finally:
        finish_cleanup.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
