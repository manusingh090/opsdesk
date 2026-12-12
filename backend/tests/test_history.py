from app.db.history import BASE_WEIGHTS, NO_TBOH_SHARE, _pg_text_array, trend_multiplier


def test_trends_built_into_the_optional_history():
    assert trend_multiplier("inventory_sync", 0) > 2  # the spike Insights should flag as Rising
    assert trend_multiplier("inventory_sync", 3) == 1
    assert trend_multiplier("special_request", 1) < 1
    assert set(BASE_WEIGHTS) >= {"refund_delay", "inventory_sync"}
    assert 0 < NO_TBOH_SHARE < 0.5


def test_postgres_array_literal_escapes_quotes():
    assert _pg_text_array(["hotel can't find booking", 'a"b']) == '{"hotel can\'t find booking","a\\"b"}'
