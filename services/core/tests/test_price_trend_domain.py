import pytest

from core.tools.domain.price_trend import build_price_series, month_window

CONTRACT = dict(
    sku="milk",
    vendor_id="vendor",
    base_unit="hộp",
    pack_qty="12",
    unit_price="120000",
    pack_spec="thùng 12 hộp",
)


def line(month, price, name="thùng 12 hộp", unit="thùng"):
    return dict(
        line_id="line",
        month=month,
        name=name,
        unit=unit,
        quantity="1",
        unit_price=price,
        amount_vnd=None,
    )


def test_monthly_prices_use_normalized_contract_base_unit_and_code_differences():
    result = build_price_series(
        contract_item=CONTRACT,
        vendor_name="Sữa",
        lines=[
            line("2026-10", "120000"),
            line("2026-11", "132000"),
            line("2026-11", "156000"),
        ],
    )
    assert result["contract_unit_price"] == "10000.000000"
    assert [
        (p["avg_unit_price"], p["min_unit_price"], p["max_unit_price"])
        for p in result["points"]
    ] == [
        ("10000.000000", "10000.000000", "10000.000000"),
        ("12000.000000", "11000.000000", "13000.000000"),
    ]
    assert result["change_vs_previous_pct"] == "20.000000"
    assert result["latest_vs_contract_pct"] == "20.000000"
    assert result["went_up"] and result["above_contract"]


def test_no_history_is_explicit_and_unknown_pack_is_excluded():
    result = build_price_series(
        contract_item=CONTRACT,
        vendor_name="Sữa",
        lines=[line("2026-11", "999000", "sữa", "thùng")],
    )
    assert (
        not result["has_history"]
        and result["points"] == []
        and result["latest_vs_contract_pct"] is None
    )
    assert result["unparsed_line_count"] == 1
    assert month_window(2026, 1, 6) == (2025, 8)


def test_incompatible_base_unit_never_becomes_a_price_increase():
    contract = dict(
        CONTRACT, base_unit="kg", pack_qty="1", unit_price="100000", pack_spec="gói 1kg"
    )
    result = build_price_series(
        contract_item=contract,
        vendor_name="Cà phê",
        lines=[line("2026-11", "999000", "cà phê", "lít")],
    )
    assert not result["has_history"]
    assert result["unparsed_line_count"] == 1


@pytest.mark.parametrize("unit_price", ["544444.444444", None])
def test_whole_dong_rounding_is_neither_above_contract_nor_a_monthly_increase(unit_price):
    contract = dict(
        CONTRACT, sku="SUG-LIQ-25KG", vendor_id="ven_01M884AMS92SKW70F02KZYE55Z",
        base_unit="kg", pack_qty="25", unit_price="544444.444444", pack_spec="can 25kg",
    )
    previous = line("2026-10", "544444.444444", "Đường lỏng can 25kg", "can")
    current = dict(
        line("2026-11", unit_price, "Đường lỏng can 25kg", "can"),
        quantity="15", amount_vnd=8166667,
    )
    result = build_price_series(contract_item=contract, vendor_name="NCC", lines=[previous, current])
    assert result["above_contract"] is False
    assert result["went_up"] is False
    assert result["latest_vs_contract_pct"] == "0.000000"
    assert result["change_vs_previous_pct"] == "0.000000"
    assert all(p["delta_vs_contract_pct"] == "0.000000" for p in result["points"])


def test_price_series_carries_human_item_name_instead_of_requiring_sku_in_answers():
    result = build_price_series(
        contract_item=dict(CONTRACT, name="Sữa tươi"), vendor_name="NCC", lines=[]
    )
    assert result["item_name"] == "Sữa tươi"


from pathlib import Path
import json

_SEED = json.loads((Path(__file__).resolve().parents[2] / "sim-world/data/demo/core_seed/vendors.json").read_text())
_ITEMS = [dict(item, vendor_id=c["vendor_id"]) for c in _SEED["vendor_contracts"] for item in c["items"]]


@pytest.mark.parametrize("item", _ITEMS, ids=lambda item: item["sku"])
def test_every_seed_contract_billed_at_contract_price_has_zero_delta(item):
    unit = item["pack_spec"].split()[0]
    result = build_price_series(
        contract_item=item, vendor_name="NCC",
        lines=[line("2026-11", item["unit_price"], item["name"] + " " + item["pack_spec"], unit.title())],
    )
    assert result["has_history"]
    assert result["latest_vs_contract_pct"] == "0.000000"
    assert not result["above_contract"]


def test_pack_base_unit_ice_keeps_the_price_per_bag():
    item = next(i for i in _ITEMS if i["sku"] == "ICE-20KG-OUT")
    result = build_price_series(contract_item=item, vendor_name="NCC", lines=[
        dict(line("2026-11", "28000", "Đá viên bao 20kg", "Bao"), quantity="120")])
    assert result["contract_unit_price"] == "28000.000000"
    assert result["latest_vs_contract_pct"] == "0.000000"
