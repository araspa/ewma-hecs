# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fetch published Australian power plans. Reading them is done in core/cdr.py.

Only three kinds of request are made, and only when somebody picks "Find my
plan" in the plan step: the list of retailers from the register, one
retailer's whole plan list, and one plan. Each carries the version headers the
data standard needs and a fixed User-Agent, and nothing about the house. The
postcode is never passed to this module: the caller filters the plan list.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .const import (
    CDR_DETAIL_VERSION,
    CDR_LIST_VERSION,
    CDR_MAX_BYTES,
    CDR_MAX_PAGES,
    CDR_MIN_VERSION,
    CDR_PAGE_SIZE,
    CDR_PLANS_PATH,
    CDR_REGISTER,
    CDR_REGISTER_VERSION,
    CDR_REQUEST_TIMEOUT_S,
    CDR_RETAILER_TIMEOUT_S,
    CDR_USER_AGENT,
)
from .core.cdr import brands

_LOGGER = logging.getLogger(__name__)


class PlanLookupError(Exception):
    """The plan data could not be fetched. The person carries on by hand."""


async def retailers(session: aiohttp.ClientSession) -> dict[str, str]:
    """Retailer names and where their plans are, from the register."""
    found = brands(await _get(session, CDR_REGISTER, CDR_REGISTER_VERSION))
    if not found:
        raise PlanLookupError("the register listed no retailers")
    return dict(found)


async def plan_pages(
    session: aiohttp.ClientSession, base: str
) -> list[Mapping[str, Any]]:
    """Every page of one retailer's current electricity plans."""
    url = _https(base) + CDR_PLANS_PATH
    pages: list[Mapping[str, Any]] = []
    try:
        async with asyncio.timeout(CDR_RETAILER_TIMEOUT_S):
            total = 1
            while len(pages) < min(total, CDR_MAX_PAGES):
                params = {
                    "type": "ALL",
                    "fuelType": "ELECTRICITY",
                    "effective": "CURRENT",
                    "page-size": str(CDR_PAGE_SIZE),
                    "page": str(len(pages) + 1),
                }
                page = await _get(session, url, CDR_LIST_VERSION, params)
                pages.append(page)
                total = _total_pages(page)
    except TimeoutError as err:
        raise PlanLookupError("the plan list took too long") from err
    return pages


async def plan_detail(
    session: aiohttp.ClientSession, base: str, plan_id: str
) -> Mapping[str, Any]:
    """One plan with its prices."""
    if not plan_id or "/" in plan_id:
        raise PlanLookupError("the plan id is not usable")
    url = f"{_https(base)}{CDR_PLANS_PATH}/{quote(plan_id, safe='@')}"
    return await _get(session, url, CDR_DETAIL_VERSION)


def _https(base: str) -> str:
    """The address without a trailing slash, refused unless it is https."""
    parts = urlsplit(base)
    if parts.scheme != "https" or not parts.hostname:
        raise PlanLookupError("the address is not https")
    return base.rstrip("/")


def _total_pages(page: Mapping[str, Any]) -> int:
    meta = page.get("meta")
    total = meta.get("totalPages") if isinstance(meta, Mapping) else None
    return total if isinstance(total, int) and total > 0 else 1


async def _get(
    session: aiohttp.ClientSession,
    url: str,
    version: str,
    params: Mapping[str, str] | None = None,
) -> Mapping[str, Any]:
    """One request. Any failure becomes PlanLookupError with a short reason."""
    _https(url)
    headers = {
        "x-v": version,
        "x-min-v": CDR_MIN_VERSION,
        "User-Agent": CDR_USER_AGENT,
    }
    try:
        async with (
            asyncio.timeout(CDR_REQUEST_TIMEOUT_S),
            session.get(
                url, params=params, headers=headers, allow_redirects=False
            ) as response,
        ):
            if response.status != 200:
                raise PlanLookupError(f"the answer was {response.status}")
            body = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                body += chunk
                if len(body) > CDR_MAX_BYTES:  # read no further than this
                    raise PlanLookupError("the answer was too big")
            data = json.loads(body)
    except TimeoutError as err:
        raise PlanLookupError("no answer in time") from err
    except (aiohttp.ClientError, ValueError, RecursionError) as err:
        raise PlanLookupError(type(err).__name__) from err
    if not isinstance(data, Mapping):
        raise PlanLookupError("the answer was not plan data")
    return data


def log_failure(err: PlanLookupError) -> None:
    """Say once in the log why a lookup failed. The postcode is never in it."""
    _LOGGER.warning("The published plans could not be fetched: %s", err)
