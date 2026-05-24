"""Small SAM.gov API client for public-document acquisition."""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


class SamApiError(RuntimeError):
    pass


class SamApiQuotaError(SamApiError):
    pass


@dataclass
class DownloadedFile:
    url: str
    content: bytes
    content_type: str = ""


@dataclass
class SamApiAttempt:
    family: str
    purpose: str
    url: str
    redacted_url: str
    http_status: int
    response_bytes: int
    top_level_keys: list[str]
    result_count: int
    payload: dict[str, Any]
    raw_response: bytes
    error_message: str = ""


class SamApiClient:
    OPPORTUNITIES_URL = "https://api.sam.gov/opportunities/v2/search"
    CONTRACT_AWARDS_URL = "https://api.sam.gov/contract-awards/v1/search"
    ENTITY_URL = "https://api.sam.gov/entity-information/v3/entities"
    EXCLUSIONS_URL = "https://api.sam.gov/entity-information/v4/exclusions"

    def __init__(self, api_key: str = "", *, timeout: int = 30, prefer_curl: bool = True) -> None:
        self.api_key = api_key
        self.timeout = timeout
        self.prefer_curl = prefer_curl and bool(shutil.which("curl"))
        self.last_attempts: list[SamApiAttempt] = []

    def has_key(self) -> bool:
        return bool(self.api_key)

    def search_opportunities(
        self,
        query: str,
        *,
        max_results: int = 10,
        piid: str = "",
        referenced_idv: str = "",
        entity: str = "",
        naics: str = "",
        psc: str = "",
        signed_date: str = "",
    ) -> list[dict[str, Any]]:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        self.last_attempts = []
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for purpose, params in self.opportunity_search_attempts(
            query,
            max_results=max_results,
            piid=piid,
            referenced_idv=referenced_idv,
            entity=entity,
            naics=naics,
            psc=psc,
            signed_date=signed_date,
        ):
            attempt = self._attempt_json("opportunities", purpose, self.OPPORTUNITIES_URL, params)
            self.last_attempts.append(attempt)
            for result in result_items(attempt.payload, "opportunities"):
                key = json.dumps(result, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    results.append(result)
        raise_if_quota_exceeded(self.last_attempts)
        return results

    def search_contract_awards(
        self,
        *,
        piid: str = "",
        referenced_idv: str = "",
        uei: str = "",
        cage: str = "",
        legal_name: str = "",
        signed_date: str = "",
        max_results: int = 10,
    ) -> list[dict[str, Any]]:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        self.last_attempts = []
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for purpose, params in self.contract_award_search_attempts(
            piid=piid,
            referenced_idv=referenced_idv,
            uei=uei,
            cage=cage,
            legal_name=legal_name,
            signed_date=signed_date,
            max_results=max_results,
        ):
            attempt = self._attempt_json("contract_awards", purpose, self.CONTRACT_AWARDS_URL, params)
            self.last_attempts.append(attempt)
            for result in result_items(attempt.payload, "contract_awards"):
                key = json.dumps(result, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    results.append(result)
        raise_if_quota_exceeded(self.last_attempts)
        return results

    def search_entities(self, *, legal_name: str = "", uei: str = "", cage: str = "", max_results: int = 10) -> list[dict[str, Any]]:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        self.last_attempts = []
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for purpose, params in self.entity_search_attempts(legal_name=legal_name, uei=uei, cage=cage, max_results=max_results):
            attempt = self._attempt_json("entity", purpose, self.ENTITY_URL, params)
            self.last_attempts.append(attempt)
            for result in result_items(attempt.payload, "entity"):
                key = json.dumps(result, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    results.append(result)
        raise_if_quota_exceeded(self.last_attempts)
        return results

    def search_exclusions(self, *, legal_name: str = "", uei: str = "", cage: str = "", max_results: int = 10) -> list[dict[str, Any]]:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        self.last_attempts = []
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for purpose, params in self.exclusion_search_attempts(legal_name=legal_name, uei=uei, cage=cage, max_results=max_results):
            attempt = self._attempt_json("exclusions", purpose, self.EXCLUSIONS_URL, params)
            self.last_attempts.append(attempt)
            for result in result_items(attempt.payload, "exclusions"):
                key = json.dumps(result, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    results.append(result)
        raise_if_quota_exceeded(self.last_attempts)
        return results

    def debug_lookup(
        self,
        *,
        piid: str = "",
        referenced_idv: str = "",
        uei: str = "",
        cage: str = "",
        entity: str = "",
        signed_date: str = "",
        max_results: int = 10,
    ) -> list[SamApiAttempt]:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        attempts: list[SamApiAttempt] = []
        for query in opportunity_debug_queries(piid=piid, referenced_idv=referenced_idv, entity=entity):
            for purpose, params in self.opportunity_search_attempts(query, max_results=max_results, piid=piid, referenced_idv=referenced_idv, entity=entity, signed_date=signed_date):
                attempts.append(self._attempt_json("opportunities", purpose, self.OPPORTUNITIES_URL, params))
        for purpose, params in self.contract_award_search_attempts(piid=piid, referenced_idv=referenced_idv, uei=uei, cage=cage, legal_name=entity, signed_date=signed_date, max_results=max_results):
            attempts.append(self._attempt_json("contract_awards", purpose, self.CONTRACT_AWARDS_URL, params))
        for purpose, params in self.entity_search_attempts(legal_name=entity, uei=uei, cage=cage, max_results=max_results):
            attempts.append(self._attempt_json("entity", purpose, self.ENTITY_URL, params))
        for purpose, params in self.exclusion_search_attempts(legal_name=entity, uei=uei, cage=cage, max_results=max_results):
            attempts.append(self._attempt_json("exclusions", purpose, self.EXCLUSIONS_URL, params))
        self.last_attempts = attempts
        return attempts

    def opportunity_search_attempts(
        self,
        query: str,
        *,
        max_results: int,
        piid: str = "",
        referenced_idv: str = "",
        entity: str = "",
        naics: str = "",
        psc: str = "",
        signed_date: str = "",
    ) -> list[tuple[str, dict[str, Any]]]:
        base = {"api_key": self.api_key, "limit": max_results, "offset": 0}
        base.update(opportunity_date_window(signed_date=signed_date, piid=piid, referenced_idv=referenced_idv))
        cleaned = query.replace('"', "").strip()
        attempts: list[tuple[str, dict[str, Any]]] = []
        if piid and cleaned.upper() == piid.strip().upper():
            attempts.append(("solicitation_number_piid", {**base, "solnum": piid}))
            attempts.append(("title_keyword_piid", {**base, "title": piid}))
        elif referenced_idv and cleaned.upper() == referenced_idv.strip().upper():
            attempts.append(("title_keyword_referenced_idv", {**base, "title": referenced_idv}))
        elif naics and cleaned == naics:
            attempts.append(("naics_code", {**base, "ncode": naics}))
        elif psc and cleaned == psc:
            attempts.append(("psc_code", {**base, "ccode": psc}))
        else:
            attempts.append(("title_keyword", {**base, "title": cleaned}))
            if any(term in cleaned.lower() for term in ("j&a", "justification")):
                attempts.append(("justification_notice_type", {**base, "title": cleaned, "ptype": "u"}))
            if any(term in cleaned.lower() for term in ("sources sought", "rfi")):
                attempts.append(("sources_sought_notice_type", {**base, "title": cleaned, "ptype": "r"}))
            if entity and piid and piid in cleaned:
                attempts.append(("award_notice_type", {**base, "title": cleaned, "ptype": "a"}))
        return dedupe_attempts(attempts)

    def contract_award_search_attempts(
        self,
        *,
        piid: str = "",
        referenced_idv: str = "",
        uei: str = "",
        cage: str = "",
        legal_name: str = "",
        signed_date: str = "",
        max_results: int,
    ) -> list[tuple[str, dict[str, Any]]]:
        base: dict[str, Any] = {"api_key": self.api_key, "limit": max_results, "offset": 0}
        if signed_date:
            base["dateSigned"] = date_range_around(signed_date)
        attempts: list[tuple[str, dict[str, Any]]] = []
        if piid:
            attempts.append(("piid_exact", {**base, "piid": piid}))
            attempts.append(("piid_exact_dhs", {**base, "piid": piid, "contractingDepartmentCode": "7000"}))
            attempts.append(("free_text_piid", {**base, "q": piid}))
        if piid and referenced_idv:
            attempts.append(("piid_referenced_idv_exact", {**base, "piid": piid, "referencedIdvPiid": referenced_idv}))
        if referenced_idv:
            attempts.append(("referenced_idv_exact", {**base, "referencedIdvPiid": referenced_idv}))
            attempts.append(("referenced_idv_dhs", {**base, "referencedIdvPiid": referenced_idv, "contractingDepartmentCode": "7000"}))
        if uei:
            attempts.append(("awardee_uei_exact", {**base, "awardeeUniqueEntityId": uei}))
        if cage:
            attempts.append(("awardee_cage_exact", {**base, "awardeeCageCode": cage}))
        if legal_name:
            attempts.append(("awardee_legal_name", {**base, "awardeeLegalBusinessName": legal_name}))
            attempts.append(("free_text_entity", {**base, "q": legal_name}))
        return dedupe_attempts(attempts)

    def entity_search_attempts(self, *, legal_name: str = "", uei: str = "", cage: str = "", max_results: int) -> list[tuple[str, dict[str, Any]]]:
        base: dict[str, Any] = {"api_key": self.api_key, "size": max_results, "page": 0}
        attempts: list[tuple[str, dict[str, Any]]] = []
        if uei:
            attempts.append(("uei_exact", {**base, "ueiSAM": uei}))
        if cage:
            attempts.append(("cage_exact", {**base, "cageCode": cage}))
        if legal_name:
            attempts.append(("legal_business_name", {**base, "legalBusinessName": legal_name}))
        return dedupe_attempts(attempts)

    def exclusion_search_attempts(self, *, legal_name: str = "", uei: str = "", cage: str = "", max_results: int) -> list[tuple[str, dict[str, Any]]]:
        base: dict[str, Any] = {"api_key": self.api_key, "page": 0, "size": max_results}
        attempts: list[tuple[str, dict[str, Any]]] = []
        if uei:
            attempts.append(("uei_exact", {**base, "ueiSAM": uei}))
        if cage:
            attempts.append(("cage_exact", {**base, "cageCode": cage}))
        if legal_name:
            attempts.append(("legal_name", {**base, "exclusionName": legal_name}))
        return dedupe_attempts(attempts)

    def download(self, url: str) -> DownloadedFile:
        if not self.api_key:
            raise SamApiError("SAM_API_KEY is not set")
        joiner = "&" if "?" in url else "?"
        signed_url = url if "api_key=" in url else f"{url}{joiner}api_key={urllib.parse.quote(self.api_key)}"
        if self.prefer_curl:
            content, content_type = self._curl_bytes(signed_url, accept="")
            return DownloadedFile(url=url, content=content, content_type=content_type)
        request = urllib.request.Request(signed_url, headers={"User-Agent": "DHS-public-document-autocollect/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return DownloadedFile(url=url, content=response.read(), content_type=response.headers.get("content-type", ""))
        except urllib.error.URLError as exc:
            raise SamApiError(str(exc)) from exc

    def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        query = urllib.parse.urlencode({key: value for key, value in params.items() if value not in (None, "")})
        full_url = f"{url}?{query}"
        if self.prefer_curl:
            data, _content_type = self._curl_bytes(full_url, accept="application/json")
            return self._decode_json(data)
        request = urllib.request.Request(full_url, headers={"Accept": "application/json", "User-Agent": "DHS-public-document-autocollect/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = response.read()
        except urllib.error.URLError as exc:
            raise SamApiError(str(exc)) from exc
        return self._decode_json(data)

    def _attempt_json(self, family: str, purpose: str, url: str, params: dict[str, Any]) -> SamApiAttempt:
        full_url = build_url(url, params)
        raw = b""
        status = 0
        payload: dict[str, Any] = {}
        error_message = ""
        try:
            if self.prefer_curl:
                raw, status = self._curl_json_with_status(full_url)
            else:
                request = urllib.request.Request(full_url, headers={"Accept": "application/json", "User-Agent": "DHS-public-document-autocollect/1.0"})
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read()
                    status = getattr(response, "status", 200)
            payload = self._decode_json(raw) if raw else {}
            if status >= 400:
                error_message = response_error_message(payload) or f"HTTP {status}"
        except (urllib.error.URLError, SamApiError) as exc:
            error_message = str(exc)
        except Exception as exc:  # pragma: no cover - defensive transport guard.
            error_message = str(exc)
        keys = list(payload.keys()) if isinstance(payload, dict) else []
        return SamApiAttempt(
            family=family,
            purpose=purpose,
            url=full_url,
            redacted_url=redact_api_key(full_url),
            http_status=status,
            response_bytes=len(raw),
            top_level_keys=keys,
            result_count=len(result_items(payload, family)),
            payload=payload,
            raw_response=raw,
            error_message=error_message,
        )

    def _decode_json(self, data: bytes) -> dict[str, Any]:
        try:
            return json.loads(data.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise SamApiError(f"non-json response from SAM API: {exc}") from exc

    def _curl_bytes(self, url: str, *, accept: str) -> tuple[bytes, str]:
        command = [
            "curl",
            "--silent",
            "--show-error",
            "--location",
            "--max-time",
            str(max(1, self.timeout)),
            "--connect-timeout",
            str(min(5, max(1, self.timeout))),
            "--user-agent",
            "DHS-public-document-autocollect/1.0",
        ]
        if accept:
            command.extend(["--header", f"Accept: {accept}"])
        command.append(url)
        completed = subprocess.run(command, capture_output=True, check=False)
        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout).decode("utf-8", errors="replace").strip()
            raise SamApiError(message or f"curl exited with status {completed.returncode}")
        return completed.stdout, ""

    def _curl_json_with_status(self, url: str) -> tuple[bytes, int]:
        command = [
            "curl",
            "--silent",
            "--show-error",
            "--location",
            "--max-time",
            str(max(1, self.timeout)),
            "--connect-timeout",
            str(min(5, max(1, self.timeout))),
            "--user-agent",
            "DHS-public-document-autocollect/1.0",
            "--header",
            "Accept: application/json",
            "--write-out",
            "\n%{http_code}",
            url,
        ]
        completed = subprocess.run(command, capture_output=True, check=False)
        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout).decode("utf-8", errors="replace").strip()
            raise SamApiError(message or f"curl exited with status {completed.returncode}")
        body, sep, status_text = completed.stdout.rpartition(b"\n")
        if not sep:
            return completed.stdout, 0
        try:
            return body, int(status_text.decode("ascii", errors="ignore") or 0)
        except ValueError:
            return body, 0


def build_url(url: str, params: dict[str, Any]) -> str:
    query = urllib.parse.urlencode({key: value for key, value in params.items() if value not in (None, "")})
    return f"{url}?{query}"


def redact_api_key(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    redacted = [(key, "REDACTED" if key.lower() == "api_key" else value) for key, value in pairs]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(redacted), parsed.fragment))


def response_error_message(payload: dict[str, Any]) -> str:
    next_access = payload.get("nextAccessTime")
    for key in ("message", "error", "detail"):
        if payload.get(key):
            message = str(payload.get(key))
            return f"{message}; next access time: {next_access}" if next_access else message
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        return json.dumps(errors[0], sort_keys=True)
    return ""


def raise_if_quota_exceeded(attempts: list[SamApiAttempt]) -> None:
    quota_attempts = [attempt for attempt in attempts if attempt.http_status == 429 or "throttled" in attempt.error_message.lower() or "quota" in attempt.error_message.lower()]
    if attempts and len(quota_attempts) == len(attempts):
        message = quota_attempts[0].error_message or "SAM API quota exceeded"
        raise SamApiQuotaError(message)


def result_items(payload: dict[str, Any], family: str = "") -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    family_keys = {
        "opportunities": ("opportunitiesData", "data", "results"),
        "contract_awards": ("contractData", "awardData", "data", "results", "contracts"),
        "entity": ("entityData", "entities", "data", "results"),
        "exclusions": ("excludedEntity", "exclusions", "data", "results"),
    }
    for key in family_keys.get(family, ()):
        if isinstance(payload.get(key), list):
            return [item for item in payload[key] if isinstance(item, dict)]
    for key in ("opportunitiesData", "contractData", "awardData", "entityData", "excludedEntity", "data", "results"):
        if isinstance(payload.get(key), list):
            return [item for item in payload[key] if isinstance(item, dict)]
    return []


def dedupe_attempts(attempts: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, dict[str, Any]]]:
    seen: set[str] = set()
    unique: list[tuple[str, dict[str, Any]]] = []
    for purpose, params in attempts:
        key = json.dumps(params, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            unique.append((purpose, params))
    return unique


def opportunity_debug_queries(*, piid: str = "", referenced_idv: str = "", entity: str = "") -> list[str]:
    queries = [
        piid,
        referenced_idv,
        entity,
        f"{piid} {entity}".strip(),
        f"J&A {entity}".strip(),
        f"justification {entity}".strip(),
        f"sole source {entity}".strip(),
        f"intent to sole source {entity}".strip(),
    ]
    return [query for query in dict.fromkeys(query for query in queries if query)]


def opportunity_date_window(*, signed_date: str = "", piid: str = "", referenced_idv: str = "") -> dict[str, str]:
    year = year_from_date(signed_date) or fiscal_year_from_identifier(piid) or fiscal_year_from_identifier(referenced_idv)
    if not year:
        return {}
    start = f"10/01/{year - 1}"
    end = f"09/30/{year}"
    return {"postedFrom": start, "postedTo": end}


def year_from_date(value: str) -> int:
    text = str(value or "").strip()
    if len(text) >= 4 and text[:4].isdigit():
        return int(text[:4])
    parts = text.replace("-", "/").split("/")
    if len(parts) == 3 and parts[2].isdigit() and len(parts[2]) == 4:
        return int(parts[2])
    return 0


def fiscal_year_from_identifier(value: str) -> int:
    text = "".join(ch for ch in str(value or "").upper() if ch.isalnum())
    for idx in range(max(0, len(text) - 2)):
        piece = text[idx : idx + 2]
        if not piece.isdigit():
            continue
        year = 2000 + int(piece)
        if 2000 <= year <= 2035 and idx + 2 < len(text) and text[idx + 2].isalpha():
            return year
    return 0


def date_range_around(value: str) -> str:
    year = year_from_date(value)
    if not year:
        return ""
    return f"[01/01/{year},12/31/{year}]"


def find_nested_values(value: Any, keys: set[str]) -> list[str]:
    found: list[str] = []
    lowered = {key.lower() for key in keys}
    if isinstance(value, dict):
        for current_key, current_value in value.items():
            if current_key.lower() in lowered and current_value not in (None, ""):
                if isinstance(current_value, (dict, list)):
                    found.append(json.dumps(current_value, sort_keys=True))
                else:
                    found.append(str(current_value))
            found.extend(find_nested_values(current_value, keys))
    elif isinstance(value, list):
        for item in value:
            found.extend(find_nested_values(item, keys))
    return found


def first_nested_value(value: Any, *keys: str) -> str:
    values = find_nested_values(value, set(keys))
    return values[0].strip() if values else ""


def extract_contract_award_fields(result: dict[str, Any]) -> dict[str, str]:
    return {
        "piid": first_nested_value(result, "piid", "awardIdPiid", "award_id_piid", "procurementInstrumentIdentifier"),
        "referenced_idv": first_nested_value(result, "referencedIdvPiid", "referencedIDVPIID", "parentAwardIdPiid", "parent_award_id_piid", "referenceIdvPiid"),
        "uei": first_nested_value(result, "awardeeUniqueEntityId", "ueiSAM", "uniqueEntityId", "recipient_uei", "prime_awardee_uei"),
        "cage": first_nested_value(result, "awardeeCageCode", "cageCode", "recipient_cage_code"),
        "awardee_name": first_nested_value(result, "awardeeLegalBusinessName", "awardeeName", "legalBusinessName", "recipient_name", "prime_awardee_name"),
        "competition": first_nested_value(result, "extentCompetedName", "extentCompeted", "extent_competed", "competition"),
        "number_of_offers": first_nested_value(result, "numberOfOffersReceived", "number_of_offers_received"),
        "set_aside": first_nested_value(result, "typeOfSetAsideName", "typeOfSetAside", "type_of_set_aside", "setAside"),
        "contract_opportunities_notice": first_nested_value(result, "contractOpportunitiesNoticeName", "contractOpportunitiesNotice", "contract_opportunities_notice"),
        "naics": first_nested_value(result, "naicsCode", "naics"),
        "psc": first_nested_value(result, "productOrServiceCode", "psc", "product_or_service_code"),
        "award_type": first_nested_value(result, "awardOrIDVTypeName", "award_type", "type"),
        "total_contract_value": first_nested_value(result, "totalDollarsObligated", "totalUltimateContractValue", "currentTotalValueOfAward", "total_contract_value"),
    }


def classify_contract_award_context(result: dict[str, Any]) -> str:
    fields = extract_contract_award_fields(result)
    competition = fields.get("competition", "").lower()
    offers = fields.get("number_of_offers", "").strip()
    set_aside = fields.get("set_aside", "").lower()
    if ("full and open" in competition or "competed" in competition) and offers not in {"", "0", "1"}:
        return "benign_procurement_context"
    if "8a" in set_aside.replace(" ", "") and offers not in {"", "0", "1"}:
        return "benign_procurement_context"
    return "award_linkage_only"
