from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from services.qr_resolver import QRCodeResolverService


class StubResolver(QRCodeResolverService):
    def _is_trusted_domain(self, domain: str) -> bool:
        return domain.endswith('fda.gov')


def test_qr_resolver_classifies_and_skips_untrusted_url() -> None:
    resolver = QRCodeResolverService()
    result = resolver.resolve({'payload': 'https://example-marketing-site.test/promo', 'page_index': 0}, follow_links=True)

    assert result['kind'] == 'trusted_web_page' or result['kind'] == 'url'
    assert result['fetch_status'] == 'skipped_untrusted'
    assert result['resolved_url'] == 'https://example-marketing-site.test/promo'


def test_qr_resolver_stores_non_url_payload_without_fetch() -> None:
    resolver = QRCodeResolverService()
    result = resolver.resolve({'payload': '0031234567890', 'page_index': 1, 'symbology': 'EAN13'})

    assert result['kind'] == 'ndc_or_barcode'
    assert result['fetch_status'] == 'not_attempted'


def test_qr_resolver_can_skip_network_fetch_but_keep_trusted_url() -> None:
    resolver = StubResolver()
    result = resolver.resolve({'payload': 'https://www.fda.gov/drugs/drug-safety-and-availability', 'page_index': 0}, follow_links=False)

    assert result['trusted'] is True
    assert result['fetch_status'] == 'skipped'
    assert result['kind'] == 'fda_med_info'
