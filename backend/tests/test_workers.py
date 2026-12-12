import asyncio

from app.workers import every


def test_loop_runs_survives_a_failure_and_stops():
    calls = []

    def job() -> str | None:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("one bad tick")
        return None

    async def run() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(every(stop, 0.01, "test job", job))
        while len(calls) < 4:
            await asyncio.sleep(0.01)
        stop.set()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(run())
    assert len(calls) >= 4  # kept going after the failing second run
