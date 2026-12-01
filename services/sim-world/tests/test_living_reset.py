"""Public sim reset preserves original sources and Dock idempotency."""
from pathlib import Path
from sim_world.store import SimWorldStore


def test_living_reset_delivers_eighteen_documents_and_original_chat_evidence():
    store = SimWorldStore(data_dir=Path(__file__).resolve().parents[1] / 'data', keys=None, webhooks=None)
    first = store.reset('demo', empty_inbox=True, living_demo=True)
    assert first['counts']['living_documents'] == 18
    assert first['counts']['delivered_inbox_messages'] == 14
    assert first['counts']['delivered_bills'] == 4
    assert first['counts']['delivered_chat_messages'] == 2
    assert store.reset('demo', empty_inbox=True, living_demo=True)['counts'] == first['counts']
    # Existing isolated Dock mode remains empty until its presenter sends a scenario.
    isolated = store.reset('demo', empty_inbox=True)
    assert isolated['counts']['delivered_inbox_messages'] == 0
    assert isolated['counts']['delivered_bills'] == 0
    assert isolated['counts']['delivered_chat_messages'] == 0


def test_clean_morning_portal_documents_are_on_the_einvoice_portal():
    import json
    import xml.etree.ElementTree as ET
    root = Path(__file__).resolve().parents[1] / 'data'
    store = SimWorldStore(data_dir=root, keys=None, webhooks=None)
    store.reset('demo', empty_inbox=True, living_demo=True)
    data = json.loads((root / 'demo/living_demo.json').read_text())
    for row in data['morning']:
        if row.get('template_id'):
            continue
        xml = ET.fromstring((root / 'demo' / row['file_path']).read_text())
        result = store.lookup_einvoice(seller_tax_id=xml.findtext('.//NBan/MST'),
                                      symbol=xml.findtext('.//KHMSHDon') + xml.findtext('.//KHHDon'),
                                      number=xml.findtext('.//SHDon'))
        assert result['found'] is True
        assert result['illegal_flag'] is False
