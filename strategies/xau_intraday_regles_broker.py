"""v1 avec les spreads du broker utilisé : spread Dukascopy x 0,556 (≈ 0,35 $ en 2025-26 au lieu de 0,63 $)."""
import importlib.util
from pathlib import Path

_s = importlib.util.spec_from_file_location("_base_v1", Path(__file__).with_name("xau_intraday_regles.py"))
_m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(_m)


class XauIntradayReglesBroker(_m.XauIntradayRegles):
    __doc__ = _m.XauIntradayRegles.__doc__ + " Spreads du broker (x 0,556)."
    facteur_spread = 0.35 / 0.63
