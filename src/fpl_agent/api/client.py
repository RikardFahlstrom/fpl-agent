# Derived from lewis-king/fpl-mcp-server (MIT); see LICENSE-THIRD-PARTY.
import asyncio
import logging
from typing import Any, Dict, List, Optional

import httpx


logger = logging.getLogger("fpl_client")


class FPLClient:
    BASE_URL = "https://fantasy.premierleague.com/api/"

    def __init__(self):
        self.session: httpx.AsyncClient | None = None
        self._session_loop: asyncio.AbstractEventLoop | None = None
        self.api_token = None
        self.team_id: Optional[int] = None
        self.user_info: Optional[Dict[str, Any]] = None  # Store user info from /me
        self.leagues: Optional[List[Dict[str, Any]]] = None  # entry/{id}/ classic leagues, once fetched
        self._reauth_hook = None

    def set_reauth_hook(self, hook) -> None:
        """Register an async callable used to recover from an expired token.

        Injected rather than imported so this module stays free of any
        dependency on the authentication path. The hook takes this client,
        refreshes its token in place, and returns True on success.
        """
        self._reauth_hook = hook

    def set_api_token(self, token: str):
        if not token.startswith("Bearer "):
            token = f"Bearer {token}"
        self.api_token = token

    def _get_session(self) -> httpx.AsyncClient:
        current_loop = asyncio.get_running_loop()
        if self.session is not None and self._session_loop is not current_loop:
            raise RuntimeError(
                "FPLClient crossed an asyncio event-loop boundary without being closed."
            )
        if self.session is None:
            self.session = httpx.AsyncClient(
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=30.0,
            )
            self._session_loop = current_loop
        return self.session

    async def _get(self, endpoint: str, params: dict | None = None,
                   allow_reauth: bool = True) -> Any:
        url = f"{self.BASE_URL}{endpoint}"
        session = self._get_session()
        headers = {}
        if self.api_token:
            headers['x-api-authorization'] = self.api_token
            headers['Authorization'] = self.api_token

        response = await session.get(url, headers=headers, params=params)

        # Every authenticated call funnels through here, so recovering from an
        # expired token in this one place covers every caller. Retry only once, so a
        # persistently rejected token surfaces as an error instead of looping.
        if response.status_code == 401 and allow_reauth and self._reauth_hook:
            logger.info("FPL rejected the token; attempting to re-authenticate.")
            if await self._reauth_hook(self):
                return await self._get(endpoint, params, allow_reauth=False)

        response.raise_for_status()
        return response.json()

    async def get_bootstrap_data(self) -> dict:
        return await self._get("bootstrap-static/")

    async def get_fixtures(self) -> list[dict]:
        return await self._get("fixtures/")

    async def get_element_summary(self, player_id: int) -> dict:
        return await self._get(f"element-summary/{player_id}/")

    async def get_manager_entry(self, team_id: int) -> dict:
        return await self._get(f"entry/{team_id}/")

    async def get_league_standings(self, league_id: int) -> dict:
        """Read every page so all members of a configured league are considered."""
        endpoint = f"leagues-classic/{league_id}/standings/"
        data = await self._get(endpoint)
        standings = data["standings"]
        page = 1
        while standings.get("has_next"):
            page += 1
            following = await self._get(endpoint, {"page_standings": page})
            standings["results"].extend(following["standings"]["results"])
            standings["has_next"] = following["standings"]["has_next"]
        return data

    async def get_manager_gameweek_picks(self, team_id: int, gameweek: int) -> dict:
        return await self._get(f"entry/{team_id}/event/{gameweek}/picks/")

    async def get_me(self) -> dict:
        return await self._get("me/")

    async def get_my_team(self, team_id: int) -> dict:
        return await self._get(f"my-team/{team_id}/")

    async def close(self):
        if self.session is not None:
            await self.session.aclose()
            self.session = None
            self._session_loop = None
