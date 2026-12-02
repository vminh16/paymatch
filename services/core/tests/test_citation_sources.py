import pytest

from core.merchant.domain.citation_sources import citation_source


def test_record_source_is_built_from_stored_call_only_and_requires_visibility():
    call = {'tool_id': 'invoice_explain', 'input': {'invoice_id': 'inv_other'}, 'output': {'number': '0007123'}}
    assert citation_source(call, lambda kind, key: key == 'inv_other') == {
        'label': 'Theo hóa đơn', 'open': {'kind': 'invoice', 'id': 'inv_other'},
    }
    assert citation_source(call, lambda *_: False) == {'label': 'Theo dữ liệu đã đối chiếu'}
    assert citation_source({'tool_id': 'inbox', 'input': {}, 'output': {'label': 'inv_secret', 'open': {'kind': 'invoice', 'id': 'inv_secret'}}}, lambda *_: True) == {'label': 'Theo dữ liệu đã đối chiếu'}


def test_aggregate_source_uses_validated_period_and_no_model_label():
    assert citation_source({'tool_id': 'payables_ledger', 'input': {}, 'output': {}}, lambda *_: True) == {'label': 'Theo sổ công nợ'}


@pytest.mark.parametrize(('tool', 'kind', 'label'), [
    ('payment_history', 'payments', 'Theo lịch sử chi tiền'),
    ('spending_summary', 'stats', 'Theo thống kê chi tiêu'),
])
def test_money_source_links_to_the_queried_period_only_if_visible(tool, kind, label):
    period = {'from': '2026-10-02', 'to': '2026-10-08'}
    call = {'tool_id': tool, 'input': period, 'output': {}}
    dated_label = f'{label}, 02/10/2026 đến 08/10/2026'

    assert citation_source(call, lambda *_: True) == {'label': dated_label, 'open': {'kind': kind, **period}}
    assert citation_source(call, lambda *_: False) == {'label': dated_label}
    assert citation_source({**call, 'input': {'from': period['from']}}, lambda *_: True) == {
        'label': label, 'open': {'kind': kind},
    }


def test_each_cited_value_opens_the_one_document_whose_own_row_carries_it_in_any_tool():
    a, b = 'inv_01M88D3C06B97Y4G0S9W8BVKN1', 'inv_01M88D3C06B97Y4G0S9W8BVKN2'
    call = {'tool_id': 'price_check', 'input': {}, 'output': {'items': [
        {'invoice_id': a, 'number': '00000744', 'total_vnd': 4214333},
        {'invoice_id': b, 'number': '980004', 'lines': [{'sku': 'x', 'unit_price': 702389}]},
        {'invoice_id': 'inv_01M88D3C06B97Y4G0S9W8BVKN3', 'number': '980003', 'provenance': 'untrusted'},
    ]}}
    yes = lambda *_: True
    assert citation_source(call, yes, ['00000744'])['open'] == {'kind': 'invoice', 'id': a}
    assert citation_source(call, yes, ['980004'])['open'] == {'kind': 'invoice', 'id': b}
    # Untrusted rows, values only in child rows, and hidden invoices never become links.
    assert 'open' not in citation_source(call, yes, ['980003'])
    assert 'open' not in citation_source(call, yes, ['702.389đ'])
    assert 'open' not in citation_source(call, lambda *_: False, ['00000744'])


def test_split_keeps_one_citation_unless_values_open_different_documents():
    from core.merchant.domain.citation_sources import split_by_source
    a, b = 'inv_01M88D3C06B97Y4G0S9W8BVKN1', 'inv_01M88D3C06B97Y4G0S9W8BVKN2'
    call = {'tool_id': 'invoice_search', 'input': {}, 'output': {'items': [{'invoice_id': a, 'number': '111'}, {'invoice_id': b, 'number': '222'}]}}
    parts = split_by_source({'tool_call_id': 'tcl', 'values': ['111', '222']}, call, lambda *_: True)
    assert [(p['values'], p['source']['open']['id']) for p in parts] == [(['111'], a), (['222'], b)]
    assert len(split_by_source({'tool_call_id': 'tcl', 'values': []}, call, lambda *_: True)) == 1
