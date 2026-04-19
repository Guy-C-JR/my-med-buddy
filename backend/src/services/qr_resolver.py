from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from html import unescape
from typing import Any


TRUSTED_QR_DOMAINS = {
    "fda.gov",
    "accessdata.fda.gov",
    "dailymed.nlm.nih.gov",
    "medlineplus.gov",
    "nih.gov",
    "drugs.com",
    "rxnorm.nlm.nih.gov",
    "medicationguides.com",
}

MANUFACTURER_HINTS = (
    "pfizer",
    "novartis",
    "merck",
    "astrazeneca",
    "gsk",
    "lilly",
    "boehringer",
    "janssen",
    "teva",
    "amgen",
)


class QRCodeResolverService:
    def __init__(self, timeout_seconds: int = 8, max_bytes: int = 400_000) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_bytes = max_bytes

    def resolve_many(self, qr_codes: list[dict[str, Any]], follow_links: bool = True) -> list[dict[str, Any]]:
        return [self.resolve(code, follow_links=follow_links) for code in qr_codes]

    def resolve(self, qr_code: dict[str, Any], follow_links: bool = True) -> dict[str, Any]:
        payload = str(qr_code.get("payload") or "").strip()
        page_index = int(qr_code.get("page_index") or 0)
        symbology = qr_code.get("symbology")
        kind = self._classify_payload(payload)

        result = {
            "page_index": page_index,
            "payload": payload,
            "symbology": symbology,
            "kind": kind,
            "fetch_status": "not_attempted",
            "resolved_url": None,
            "final_url": None,
            "domain": None,
            "title": None,
            "content_type": None,
            "snippet": None,
            "trusted": False,
            "warnings": [],
        }

        if kind != "url":
            return result

        parsed = urllib.parse.urlparse(payload)
        domain = (parsed.netloc or "").lower()
        trusted = self._is_trusted_domain(domain)
        result["resolved_url"] = payload
        result["domain"] = domain
        result["trusted"] = trusted
        result["kind"] = self._classify_url(domain, parsed.path)

        if not follow_links:
            result["fetch_status"] = "skipped"
            return result

        if not trusted:
            result["fetch_status"] = "skipped_untrusted"
            result["warnings"].append(
                "QR destination was not on the trusted allowlist. URL was stored but not fetched."
            )
            return result

        try:
            request = urllib.request.Request(payload, headers={"User-Agent": "MyMedBuddy/1.0"})
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                content_type = response.headers.get("Content-Type", "")
                final_url = response.geturl()
                raw = response.read(self.max_bytes)

            result["fetch_status"] = "fetched"
            result["final_url"] = final_url
            result["content_type"] = content_type
            result["domain"] = urllib.parse.urlparse(final_url).netloc.lower()
            result["title"] = self._extract_title(raw, content_type, final_url)
            result["snippet"] = self._extract_snippet(raw, content_type)
            if "pdf" in content_type.lower():
                result["warnings"].append(
                    "PDF content was detected. Only lightweight metadata extraction was performed."
                )
        except urllib.error.HTTPError as exc:
            result["fetch_status"] = f"http_{exc.code}"
            result["warnings"].append(f"QR destination returned HTTP {exc.code}.")
        except urllib.error.URLError as exc:
            result["fetch_status"] = "unreachable"
            result["warnings"].append(f"QR destination could not be reached: {exc.reason}.")
        except Exception as exc:  # pragma: no cover - defensive
            result["fetch_status"] = "failed"
            result["warnings"].append(f"QR destination processing failed: {exc}.")

        return result

    def _classify_payload(self, payload: str) -> str:
        if re.match(r"^https?://", payload, re.IGNORECASE):
            return "url"
        if re.match(r"^\d{10,14}$", payload):
            return "ndc_or_barcode"
        return "opaque_payload"

    def _classify_url(self, domain: str, path: str) -> str:
        if any(hint in domain for hint in MANUFACTURER_HINTS):
            return "manufacturer_page"
        if domain.endswith("fda.gov"):
            return "fda_med_info"
        if "dailymed" in domain:
            return "medication_guide"
        if path.lower().endswith(".pdf"):
            return "pdf_document"
        if "portal" in domain or "pharmacy" in domain:
            return "pharmacy_portal"
        return "trusted_web_page"

    def _is_trusted_domain(self, domain: str) -> bool:
        return any(domain == allowed or domain.endswith(f".{allowed}") for allowed in TRUSTED_QR_DOMAINS)

    def _extract_title(self, raw: bytes, content_type: str, url: str) -> str | None:
        if "html" in content_type.lower() or not content_type:
            text = raw.decode("utf-8", errors="ignore")
            match = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
            if match:
                return unescape(re.sub(r"\s+", " ", match.group(1))).strip()[:180]
        parsed = urllib.parse.urlparse(url)
        name = parsed.path.rsplit("/", 1)[-1].strip()
        return name or None

    def _extract_snippet(self, raw: bytes, content_type: str) -> str | None:
        if "pdf" in content_type.lower():
            return "PDF linked from QR code. Metadata stored for review."

        text = raw.decode("utf-8", errors="ignore")
        text = re.sub(r"<script.*?</script>", " ", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<style.*?</style>", " ", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        text = unescape(re.sub(r"\s+", " ", text)).strip()
        return text[:500] if text else None
