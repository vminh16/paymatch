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
