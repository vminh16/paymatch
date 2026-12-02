"""Merchant-only source links; stored citations and agent history stay unchanged."""
from collections.abc import Callable
from datetime import date
from typing import Any

from core.merchant.domain.conversation_answer import value_in_output
from core.merchant.domain.question_context import DOCUMENT_ID, cited_document_rows

_RECORDS = {
    'invoices': ('invoice', 'invoice_id', 'Theo hóa đơn'),
    'invoice_search': ('invoice', 'invoice_id', 'Theo hóa đơn'),
    'invoice_explain': ('invoice', 'invoice_id', 'Theo hóa đơn'),
    'purchase_orders': ('purchase_order', 'purchase_order_id', 'Theo đơn nhập hàng'),
    'goods_receipts': ('purchase_order', 'purchase_order_id', 'Theo phiếu nhập kho'),
    'vendor_registry': ('vendor', 'vendor_id', 'Theo danh bạ nhà cung cấp'),
    'vendor_contracts': ('vendor', 'vendor_id', 'Theo hợp đồng nhà cung cấp'),
}
_AGGREGATES = {
    'spending_summary': ('stats', 'Theo thống kê chi tiêu'),
    'vendor_stats': ('stats', 'Theo thống kê nhà cung cấp'),
    'price_trend': ('stats', 'Theo lịch sử giá mua'),
    'utility_summary': ('stats', 'Theo tổng hợp điện nước'),
    'payment_history': ('payments', 'Theo lịch sử chi tiền'),
    'daily_digest': ('stats', 'Theo tổng hợp trong ngày'),
    'account_balance': ('cashflow', 'Theo số dư và hạn trả'),
}


_ID_FIELDS = {'invoice_id': ('invoice', 'Theo hóa đơn'), 'purchase_order_id': ('purchase_order', 'Theo đơn nhập hàng')}


def _rows(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from _rows(child)
    elif isinstance(node, list):
        for child in node:
            yield from _rows(child)


def _document_of_value(output: Any, value: str, visible: Callable[[str, str], bool]) -> dict[str, Any] | None:
    """The one trusted record (invoice or order) in any tool output whose own fields carry this cited value."""
    found: set[tuple[str, str, str]] = set()
    for row in _rows(output):
        if row.get('provenance') == 'untrusted':
            continue
        for field, (kind, label) in _ID_FIELDS.items():
            key = row.get(field)
            own = {k: v for k, v in row.items() if not isinstance(v, (dict, list))}
            if isinstance(key, str) and DOCUMENT_ID.fullmatch(key) and value_in_output(own, value):
                found.add((kind, key, label))
                break
    if len(found) != 1:
        return None
    kind, key, label = found.pop()
    return {'label': label, 'open': {'kind': kind, 'id': key}} if visible(kind, key) else None


def citation_source(
    call: dict[str, Any] | None, visible: Callable[[str, str], bool], values: list[str] | None = None,
) -> dict[str, Any]:
    if not call:
        return {'label': 'Theo dữ liệu đã đối chiếu'}
    if values and len(values) == 1:
        exact = _document_of_value(call.get('output'), values[0], visible)
        if exact:
            return exact
    tool = call['tool_id']
    inputs, output = call.get('input') or {}, call.get('output') or {}
    if tool in _RECORDS:
        kind, field, label = _RECORDS[tool]
        candidates = cited_document_rows(call, values or [])
        matches = [key for candidate_kind, key in candidates if candidate_kind == kind and visible(kind, key)]
        key = matches[0] if len(matches) == 1 else None
        if not candidates and tool not in {'invoice_search', 'invoices'}:
            key = inputs.get(field) or (output.get(field) if isinstance(output, dict) else None)
        if key and visible(kind, key):
            return {'label': label, 'open': {'kind': kind, 'id': key}}
        return {'label': 'Theo dữ liệu đã đối chiếu'}
    if tool in _AGGREGATES:
        kind, label = _AGGREGATES[tool]
        result: dict[str, Any] = {'label': label}
        if visible(kind, ''):
            result['open'] = {'kind': kind}
    else:
        result = {'label': 'Theo sổ công nợ' if tool == 'payables_ledger' else 'Theo dữ liệu đã đối chiếu'}
    try:
        start, end = (date.fromisoformat(inputs[k]) for k in ('from', 'to'))
    except (KeyError, TypeError, ValueError):
        return result
    if start > end:
        return result
    result['label'] += f", {start:%d/%m/%Y} đến {end:%d/%m/%Y}"
    if tool in {'spending_summary', 'payment_history'} and 'open' in result:
        result['open'].update({'from': start.isoformat(), 'to': end.isoformat()})
    return result


def split_by_source(
    citation: dict[str, Any], call: dict[str, Any] | None, visible: Callable[[str, str], bool],
) -> list[dict[str, Any]]:
    """Values that open different documents get their own citation, so each invoice number opens its own invoice."""
    values = citation.get('values') or []
    whole = citation_source(call, visible, values)
    groups: dict[str, tuple[dict[str, Any], list[str]]] = {}
    for value in values:
        single = _document_of_value((call or {}).get('output'), value, visible) or whole
        groups.setdefault(repr(single), (single, []))[1].append(value)
    if len(groups) <= 1:
        return [dict(citation, source=whole)]
    return [dict(citation, values=vals, source=source) for source, vals in groups.values()]
