# ML Trading Research and Backtester

A Python research project that asks one question: **does a trading idea still make money after costs, once it is tested honestly?**

It contains a bar-by-bar backtesting engine, machine learning pipelines, and the written rules of each experiment. Most ideas failed, and the failures are reported here.

## Method

- **Rules first, results second.** Hypotheses, parameters and pass/fail criteria are written down before a test runs. The protocols are in [`docs/`](docs). Their fingerprints are listed in [`docs/EMPREINTES.md`](docs/EMPREINTES.md); some were recalculated after personal comments were removed.
- **No look-ahead.** A strategy decides at the close of a bar and trades on the next one. Macro data is delayed to its assumed publication date, and tests check for leakage.
- **Realistic costs.** Spreads, commissions and financing are modelled where they apply, with a doubled-cost check on key results.
- **Separate periods.** Later phases use a development period, a confirmation period, a test period and a final sealed window that is opened once.
- **Multiple testing.** Every trial is counted, and the Deflated Sharpe Ratio adjusts for the number of attempts.

## Results

### Daily machine learning, 10 markets, 2012-2026

Walk-forward training, retrained every year. Sharpe ratios are net of spread costs and exclude financing.

| Strategy | Net Sharpe |
|---|---|
| **12-month momentum (benchmark)** | **0.70** |
| Buy and hold | 0.68 |
| Extra Trees | 0.49 |
| Random forest | 0.45 |
| Soft-voting ensemble | 0.42 |
| Logistic regression | 0.39 |
| LightGBM | 0.26 |

No model beat the simple benchmark. Direction accuracy was about 53%, close to the 52.7% share of rising days, and high turnover consumed most of the remaining edge.

### Intraday gold

Eight variants of published effects were tested. **None passed all the criteria**, so the study stopped there, as planned. See [`RAPPORT_OR.md`](RAPPORT_OR.md) (in French).

### 12-month momentum on 14 futures

| Period | Net Sharpe |
|---|---|
| Development, 2002-2016 | 0.58 |
| Confirmation, 2017-2021 | 0.81 |
| Test, 2022 to April 2026 | 0.60 |

On the sealed window (May to October 2026), opened once, the strategy returned **+2.15% net**.

**This is not proof of an edge.** Six months is a short window. After accounting for 99 trials, the Deflated Sharpe Ratio on the confirmation period was only 0.13, far below the usual 0.95 threshold.

## Repository

| Folder | Content |
|---|---|
| `bt/` | Backtesting engine, indicators, HTML reports, trial registry |
| `algo_ia/` | Daily ML experiments: features, models, walk-forward training, statistics |
| `mlintra/` | Intraday and monthly ML pipelines, purged cross-validation, futures studies |
| `gold/`, `xau/` | Intraday gold research |
| `strategies/` | Strategy definitions, including two simple examples |
| `demo/` | Demo-account execution bridge for MetaTrader 5 and paper tracking |
| `docs/` | Design notes and experiment protocols |
| `tests/` | Engine, leakage, cost and strategy tests |

## Running it

Requires Python 3 and `numpy`, `pandas`, `pyarrow`, `scikit-learn`, `lightgbm`, `scipy`, `joblib`, `holidays` and `pytest`.

```bash
python -m bt strategies/exemple_croisement_mm.py
```

**Market data and raw result files are not included.** The engine reads local Dukascopy files from the folder set in `ALGO_DONNEES`; some research scripts expect `~/projets/algo-donnees`. Tests that use market data also need these files.

Code comments and research notes are in French.

## Disclaimer

Research and educational project. Nothing here is investment advice.
