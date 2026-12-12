"""Chart layer toggles and declutter defaults."""
from __future__ import annotations

from aeigis.dashboard import (
    CHART_LAYERS,
    DEFAULT_LAYER_STATE,
    build_chart_payload,
    declutter_overlays,
    layer_config,
    overlays_from_bundle,
)
from aeigis.contracts.enums import Timeframe
from aeigis.smc import analyze
from tests.unit.smc_fixtures import (
    AS_OF,
    SYMBOL,
    bullish_h4,
    cfg,
    m15_bos,
    m5_confirm,
)


def _overlays():
    bundle = analyze(
        SYMBOL, bullish_h4(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF
    )
    return overlays_from_bundle(bundle)


def test_layer_config_lists_every_eye_toggle_and_clean_defaults() -> None:
    config = layer_config()
    ids = [layer["id"] for layer in config["definitions"]]
    assert ids == [
        "order_blocks",
        "structure",
        "fvg",
        "swings",
        "trade",
        "equilibrium",
    ]
    assert [layer["label"] for layer in CHART_LAYERS] == [
        "Order Blocks",
        "BOS/CHoCH",
        "FVG",
        "Swing points",
        "Trade levels",
        "Equilibrium",
    ]
    assert config["defaults"] == DEFAULT_LAYER_STATE
    assert DEFAULT_LAYER_STATE == {
        "order_blocks": True,
        "structure": True,
        "fvg": False,
        "swings": False,
        "trade": True,
        "equilibrium": True,
    }


def test_defaults_clutter_fewer_order_blocks_and_no_fvg_or_swings() -> None:
    overlays = _overlays()
    filtered = declutter_overlays(overlays)
    kinds = [box["kind"] for box in filtered["boxes"]]
    assert "ORDER_BLOCK" in kinds
    assert "FVG" not in kinds
    assert not any(marker["kind"] == "SWING" for marker in filtered["markers"])
    order_blocks = [
        box for box in filtered["boxes"] if box["kind"] == "ORDER_BLOCK"
    ]
    assert sum(1 for box in order_blocks if box.get("emphasis")) == 1
    assert all(box["label"] == "OB" for box in order_blocks)
    segments = filtered["segments"]
    assert segments
    assert all(segment["label"] == segment["kind"] for segment in segments)
    assert sum(1 for segment in segments if segment.get("emphasis")) == 1


def test_toggles_show_fvg_swings_and_keep_labels_concise() -> None:
    overlays = _overlays()
    overlays["boxes"].append(
        {
            "kind": "FVG",
            "label": "FVG BULLISH",
            "startTime": 10,
            "endTime": 20,
            "low": 1.1,
            "high": 1.2,
            "color": "#1f9d55",
            "status": "OPEN",
        }
    )
    filtered = declutter_overlays(
        overlays, {"fvg": True, "swings": True}
    )
    fvg = [box for box in filtered["boxes"] if box["kind"] == "FVG"]
    assert fvg and fvg[0]["label"] == "FVG"
    swings = [
        marker for marker in filtered["markers"] if marker["kind"] == "SWING"
    ]
    assert swings
    assert all(marker["text"] == "" for marker in swings)


def test_declutter_keeps_only_recent_structure_labels() -> None:
    segments = [
        {
            "kind": "BOS",
            "label": "BOS BULLISH",
            "startTime": index,
            "endTime": index,
            "startPrice": 1.0,
            "endPrice": 1.1,
            "color": "#1f9d55",
        }
        for index in range(12)
    ]
    markers = [
        {
            "kind": "BOS",
            "time": index,
            "price": 1.0,
            "color": "#1f9d55",
            "text": "BOS BULLISH",
            "shape": "arrowUp",
            "position": "belowBar",
        }
        for index in range(10)
    ]
    filtered = declutter_overlays(
        {"boxes": [], "segments": segments, "markers": markers, "priceLines": []}
    )
    assert len(filtered["segments"]) == 8
    assert all(segment["label"] == "BOS" for segment in filtered["segments"])
    assert sum(1 for segment in filtered["segments"] if segment.get("emphasis")) == 1
    assert sum(
        1 for segment in filtered["segments"] if segment.get("labelVisible")
    ) == 3
    labelled = [marker for marker in filtered["markers"] if marker.get("text")]
    assert len(labelled) == 4
    assert all(marker["text"] == "BOS" for marker in labelled)


def test_trade_and_equilibrium_layers_can_be_hidden() -> None:
    payload = build_chart_payload(
        {
            (SYMBOL, Timeframe.H4): bullish_h4(),
            (SYMBOL, Timeframe.M15): m15_bos(),
            (SYMBOL, Timeframe.M5): m5_confirm(),
        },
        symbols=[SYMBOL],
        trades=[
            {
                "symbol": SYMBOL,
                "side": "LONG",
                "entry": "1.1050",
                "stop": "1.1000",
                "target": "1.1100",
                "time": AS_OF.isoformat(),
                "timeframe": "M15",
            }
        ],
        config=cfg(),
        now=AS_OF,
    )
    overlays = payload["series"][SYMBOL]["M15"]["overlays"]
    with_trade = declutter_overlays(overlays)
    titles = {line["title"] for line in with_trade["priceLines"]}
    assert {"Entry", "SL", "TP", "Equilibrium"} <= titles
    without = declutter_overlays(
        overlays, {"trade": False, "equilibrium": False}
    )
    assert all(
        line["kind"] not in {"ENTRY", "STOP", "TARGET", "EQUILIBRIUM"}
        for line in without["priceLines"]
    )
    assert not any(
        marker["kind"] == "TRADE_ENTRY" for marker in without["markers"]
    )
    assert payload["layers"]["defaults"] == DEFAULT_LAYER_STATE
