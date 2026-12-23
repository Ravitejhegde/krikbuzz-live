"""The app visits its own public address so a free host does not put it to sleep."""
import asyncio

import httpx

from app.main import keep_awake


def test_visits_the_health_page_again_and_again_even_after_a_failure():
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if len(seen) == 2:
            raise httpx.ConnectError("the network blinked")
        return httpx.Response(200, json={"status": "ok"})

    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        task = asyncio.create_task(keep_awake("https://demo.example/", 0.01, client))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if len(seen) >= 4:
                break
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await client.aclose()

    asyncio.run(run())
    assert len(seen) >= 4, "kept visiting after the failed second visit"
    assert set(seen) == {"https://demo.example/api/health"}
