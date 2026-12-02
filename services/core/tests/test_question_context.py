from core.merchant.domain.question_context import cited_document_rows, resolve_question


INVOICE = {"kind": "invoice", "id": "inv_" + "A" * 26}
OTHER = {"kind": "invoice", "id": "inv_" + "B" * 26}
ORDER = {"kind": "purchase_order", "id": "po_" + "C" * 26}


def test_only_certain_references_become_focus():
    assert resolve_question("Hóa đơn đó còn thiếu gì?", [INVOICE, ORDER], None) == ("resolved", INVOICE)
    assert resolve_question("Hóa đơn đó còn thiếu gì?", [INVOICE, OTHER], None) == ("needs_clarification", None)
    assert resolve_question("Cái đầu tiên thì sao?", [OTHER, INVOICE], None) == ("resolved", OTHER)
    assert resolve_question("Đơn đó đã giao chưa?", [ORDER], None) == ("resolved", ORDER)
    assert resolve_question("Vậy còn thiếu gì?", [], None) == ("needs_clarification", None)
    assert resolve_question(f"Tra {OTHER['id']}", [INVOICE], None) == ("resolved", OTHER)
    assert resolve_question(f"Tra {OTHER['id']}", [OTHER], INVOICE) == ("resolved", INVOICE)
    assert resolve_question("Còn bao nhiêu hóa đơn chưa trả?", [], None) == ("as_is", None)


def test_refs_come_from_typed_results_and_keep_list_order():
    call = {"tool_id": "invoice_search", "output": {"items": [
        {"invoice_id": OTHER["id"], "total_vnd": 4000},
        {"invoice_id": ORDER["id"], "total_vnd": 5000},
        {"invoice_id": INVOICE["id"], "total_vnd": 7000},
        {"invoice_id": "inv_" + "D" * 26, "provenance": "untrusted"},
    ]}}
    assert cited_document_rows(call, ["7000"]) == [("invoice", INVOICE["id"])]
    assert cited_document_rows(call, ["2"]) == [("invoice", OTHER["id"]), ("invoice", INVOICE["id"])]
