"""Indicateurs. Tous n'utilisent que le passé et la bougie en cours (jamais shift(-1))."""
import numpy as np
import pandas as pd


def sma(x, n): return x.rolling(n).mean()
def ema(x, n): return x.ewm(span=n, adjust=False).mean()
def rma(x, n): return x.ewm(alpha=1 / n, adjust=False).mean()
def plus_haut(x, n): return x.rolling(n).max()
def plus_bas(x, n): return x.rolling(n).min()
def precedent(x, n=1): return x.shift(n)


def rsi(x, n=14):
    d = x.diff()
    up, dn = rma(d.clip(lower=0), n), rma(-d.clip(upper=0), n)
    return 100 - 100 / (1 + up / dn)


def true_range(d):
    pc = d.close.shift()
    return pd.concat([d.high - d.low, (d.high - pc).abs(), (d.low - pc).abs()], axis=1).max(axis=1)


def atr(d, n=14): return rma(true_range(d), n)


def bollinger(x, n=20, k=2.0):
    m, s = sma(x, n), x.rolling(n).std()
    return m - k * s, m, m + k * s


def macd(x, rapide=12, lent=26, signal=9):
    ligne = ema(x, rapide) - ema(x, lent)
    sig = ema(ligne, signal)
    return ligne, sig, ligne - sig


def adx(d, n=14):
    up, dn = d.high.diff(), -d.low.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=d.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=d.index)
    at = atr(d, n)
    pdi, mdi = 100 * rma(pdm, n) / at, 100 * rma(mdm, n) / at
    return rma(100 * (pdi - mdi).abs() / (pdi + mdi), n)


def volatilite(x, n=20):
    """Écart-type des rendements logarithmiques sur n bougies (non annualisé)."""
    return np.log(x).diff().rolling(n).std()


def croise_haut(a, b):
    b = b if isinstance(b, pd.Series) else pd.Series(b, index=a.index)
    return (a > b) & (a.shift() <= b.shift())


def croise_bas(a, b):
    b = b if isinstance(b, pd.Series) else pd.Series(b, index=a.index)
    return (a < b) & (a.shift() >= b.shift())
