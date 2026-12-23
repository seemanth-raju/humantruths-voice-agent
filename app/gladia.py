"""Pipecat 0.0.108 Gladia adapter honoring configured HTTP proxies."""
import asyncio

import aiohttp
from pipecat.services.gladia.stt import GladiaSTTService

from app.turns import KeepsFinalWords

class ProxyAwareGladiaSTTService(KeepsFinalWords, GladiaSTTService):
    async def _setup_gladia(self, settings: dict):
        # aiohttp does not use standard proxy settings by default.
        params = {"region": self._region} if self._region else {}
        async with aiohttp.ClientSession(
            trust_env=True, timeout=aiohttp.ClientTimeout(total=20)
        ) as session:
            for attempt in range(6):
                async with session.post(
                    self._url, headers={"X-Gladia-Key": self._api_key},
                    json=settings, params=params,
                ) as response:
                    if response.ok:
                        return await response.json()
                    # A previous call's session can take seconds to be released. Without a
                    # retry the agent would speak but never hear the participant.
                    if response.status != 429 or attempt == 5:
                        raise RuntimeError(f"Gladia session initialization HTTP {response.status}")
                print("Speech recognition busy; retrying.", flush=True)
                await asyncio.sleep(1.5)
