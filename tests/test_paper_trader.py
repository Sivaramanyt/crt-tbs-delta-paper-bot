from execution.paper_trader import validate_trade

def test_valid_long_at_two_r():
    assert validate_trade(100,99,102,"long",2)

def test_less_than_two_r_rejected():
    assert not validate_trade(100,99,101.5,"long",2)

def test_valid_short_at_two_r():
    assert validate_trade(100,101,98,"short",2)
