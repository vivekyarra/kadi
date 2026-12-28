from kadi.alerts import candidates,source_url
import pytest

def test_alert_candidates_from_arbitrary_text():
    x=candidates("Quality notice\nManufacturer: Fictional Works\nBatch numbers: Q-552, Q-553\nThis is unverified")
    assert x["maker_candidates"][0]["value"]=="Fictional Works"
    assert [a["value"] for a in x["batch_candidates"]]==["Q-552","Q-553"]
    assert not x["source_verified"]
    assert not candidates("The batch is not specified")["batch_candidates"]
    with pytest.raises(ValueError): source_url("javascript:alert(1)")

