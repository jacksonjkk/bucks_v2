"""Supported forex pairs and their Yahoo seed symbols.

Deriv is the primary trading feed. Yahoo is used only for older daily bars
that warm up the 200-period D1 EMA; recent bars always come from Deriv.

The 25 forex symbols below are the full live list returned by Deriv's
``active_symbols`` endpoint at the time this registry was created.
"""

from __future__ import annotations

PAIRS: dict[str, str] = {
    # Major pairs.
    "frxAUDUSD": "AUDUSD=X",
    "frxEURUSD": "EURUSD=X",
    "frxGBPUSD": "GBPUSD=X",
    "frxNZDUSD": "NZDUSD=X",
    "frxUSDCAD": "CAD=X",
    "frxUSDCHF": "CHF=X",
    "frxEURGBP": "EURGBP=X",
    "frxEURAUD": "EURAUD=X",
    "frxEURCAD": "EURCAD=X",
    "frxEURCHF": "EURCHF=X",
    "frxEURJPY": "EURJPY=X",
    "frxGBPJPY": "GBPJPY=X",
    "frxUSDJPY": "USDJPY=X",
    # Minor pairs.
    "frxAUDCAD": "AUDCAD=X",
    "frxAUDCHF": "AUDCHF=X",
    "frxAUDJPY": "AUDJPY=X",
    "frxAUDNZD": "AUDNZD=X",
    "frxEURNZD": "EURNZD=X",
    "frxGBPAUD": "GBPAUD=X",
    "frxGBPCAD": "GBPCAD=X",
    "frxGBPCHF": "GBPCHF=X",
    "frxGBPNZD": "GBPNZD=X",
    "frxNZDJPY": "NZDJPY=X",
    # Other forex.
    "frxUSDMXN": "MXN=X",
    "frxUSDPLN": "PLN=X",
}

# Display prices use 5 decimals for most forex pairs and 3 for JPY pairs.
JPY_PAIRS = {"frxAUDJPY", "frxEURJPY", "frxGBPJPY", "frxNZDJPY", "frxUSDJPY"}

SUPPORTED_SYMBOLS = tuple(PAIRS)


def pair_name(symbol: str) -> str:
    raw = symbol[3:] if symbol.lower().startswith("frx") else symbol
    raw = raw.upper()
    if len(raw) == 6:
        return f"{raw[:3]}/{raw[3:]}"
    return raw


def decimal_places(symbol: str) -> int:
    return 3 if symbol in JPY_PAIRS else 5
