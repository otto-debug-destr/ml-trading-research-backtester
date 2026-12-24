"""LECTURE SEULE : conditions de swap broker des 10 symboles (symbol_info). N'envoie aucun ordre."""
import json
from pont import Pont
from releve_spreads import SYMBOLES

CHAMPS = ("swap_mode", "swap_long", "swap_short", "swap_rollover3days", "trade_contract_size", "point", "digits",
          "currency_base", "currency_profit", "currency_margin", "bid", "ask")
p = Pont(log=lambda *a: None)
out = {}
for m, s in SYMBOLES.items():
    i = p.appel("symbol_info", s) or {}
    out[m] = {k: i.get(k) for k in CHAMPS} | {"symbole": s}
print(json.dumps(out, indent=1))
