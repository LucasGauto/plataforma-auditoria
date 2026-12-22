import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from claude_lote import revisor_de  # noqa: E402


def test_solo_se_audita_lo_que_claude_confirma_sin_dudas():
    assert revisor_de("sin daño", "sin daño", False, False) == ("claude", True)
    assert revisor_de("sin daño", "daño leve", False, False) == ("claude-cambio", False)
    assert revisor_de("sin daño", "sin daño", True, False) == ("claude-dudoso", False)
    assert revisor_de("sin daño", "sin daño", False, True) == ("claude-dudoso", False)
    assert revisor_de("", "sin daño", False, False) == ("claude-cambio", False)
