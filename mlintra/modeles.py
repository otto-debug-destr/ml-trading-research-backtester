"""Modèles du protocole v1.3 : logistique, forêt et Extra Trees (arbres codés à la main sur tirages par BLOCS
date-session), LightGBM, vote souple calibré. Réglages FIXES. Même politique de valeurs manquantes pour tous."""
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier, ExtraTreeClassifier

GRAINE = 20261125
N_ARBRES = 500
FRACTION_FEUILLE = 0.01
CATEGORIES = {"session": ["Asie", "Europe", "US"], "classe": ["change", "metaux", "energie", "indices"]}


# ------------------------------------------------------------------ préparation
class Preparation:
    """Variables v_* + catégories en indicatrices ; médiane d'entraînement + indicatrice « manquant »."""

    def fit(self, t: pd.DataFrame):
        X = self._brut(t)
        self.mediane = X.median()
        self.avec_manquant = [c for c in X.columns if X[c].isna().any()]
        self.colonnes = list(X.columns) + [f"manque_{c}" for c in self.avec_manquant]
        return self

    def _brut(self, t):
        X = t[[c for c in t.columns if c.startswith("v_")]].astype(float).copy()
        X["sens"] = t["sens"].astype(float)
        X["ete_us"] = t["ete_us"].astype(float)
        for col, mods in CATEGORIES.items():
            for m in mods:
                X[f"{col}_{m}"] = (t[col] == m).astype(float)
        return X

    def transform(self, t) -> np.ndarray:
        X = self._brut(t)
        for c in self.avec_manquant:
            X[f"manque_{c}"] = X[c].isna().astype(float)
        X = X.fillna(self.mediane).fillna(0.0)
        return X[self.colonnes].to_numpy(dtype=float)


def poids(t: pd.DataFrame, y: np.ndarray) -> np.ndarray:
    """1 / nb de trades de la même date-session × équilibrage des classes (calculé sur ces données)."""
    cle = t["jour"].astype(str) + "|" + t["session"].astype(str)
    w = 1.0 / cle.map(cle.value_counts()).to_numpy(dtype=float)
    n, n1 = len(y), y.sum()
    wc = np.where(y == 1, n / (2 * max(n1, 1)), n / (2 * max(n - n1, 1)))
    w = w * wc
    return w / w.mean()


def blocs(t: pd.DataFrame) -> np.ndarray:
    cle = t["jour"].astype(str) + "|" + t["session"].astype(str)
    return pd.factorize(cle)[0]


# ------------------------------------------------------------------ arbres sur tirages par blocs
def _un_arbre(classe, X, y, w, b, n_blocs, graine):
    rng = np.random.default_rng(graine)
    tirage = rng.integers(0, n_blocs, n_blocs)
    compte = np.bincount(tirage, minlength=n_blocs)[b]
    ww = w * compte
    m = ww > 0
    arbre = classe(max_features="sqrt", min_weight_fraction_leaf=FRACTION_FEUILLE, random_state=int(graine % 2**31))
    arbre.fit(X[m], y[m], sample_weight=ww[m])
    return arbre


class ForetBlocs:
    def __init__(self, extra: bool = False, n_arbres: int = N_ARBRES, graine: int = GRAINE, n_jobs: int = -1):
        self.classe = ExtraTreeClassifier if extra else DecisionTreeClassifier
        self.n_arbres, self.graine, self.n_jobs = n_arbres, graine, n_jobs

    def fit(self, X, y, w, b):
        n_blocs = int(b.max()) + 1
        self.arbres = Parallel(n_jobs=self.n_jobs)(
            delayed(_un_arbre)(self.classe, X, y, w, b, n_blocs, self.graine + k) for k in range(self.n_arbres))
        return self

    def predict_proba1(self, X):
        p = np.zeros(len(X))
        for a in self.arbres:
            pa = a.predict_proba(X)
            p += pa[:, list(a.classes_).index(1)] if 1 in a.classes_ else 0.0
        return p / len(self.arbres)


class Logistique:
    def fit(self, X, y, w, b=None):
        self.sc = StandardScaler().fit(X)
        self.m = LogisticRegression(C=0.1, max_iter=3000).fit(self.sc.transform(X), y, sample_weight=w)
        return self

    def predict_proba1(self, X):
        return self.m.predict_proba(self.sc.transform(X))[:, 1]


class GBM:
    def fit(self, X, y, w, b=None):
        import lightgbm as lgb
        self.m = lgb.LGBMClassifier(num_leaves=7, learning_rate=0.05, n_estimators=300,
                                    min_child_samples=max(1, int(FRACTION_FEUILLE * len(y))),
                                    colsample_bytree=0.7, subsample=0.7, subsample_freq=1, reg_lambda=1.0,
                                    random_state=GRAINE, verbose=-1, n_jobs=-1)
        self.m.fit(X, y, sample_weight=w)
        return self

    def predict_proba1(self, X):
        return self.m.predict_proba(X)[:, 1]


# ------------------------------------------------------------------ calibration et ensemble
class Calibre:
    def fit(self, p_cal, y_cal):
        self.iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(p_cal, y_cal)
        return self

    def __call__(self, p):
        return np.clip(self.iso.predict(p), 0.01, 0.99)


def entrainer_et_predire(t_train, t_cal, t_val, n_arbres: int = N_ARBRES) -> dict:
    """Entraîne les 4 membres sur train, calibre sur cal, prédit cal et val. Renvoie les probabilités CALIBRÉES."""
    prep = Preparation().fit(t_train)
    Xtr, Xca, Xva = prep.transform(t_train), prep.transform(t_cal), prep.transform(t_val)
    ytr, yca = t_train["cible"].to_numpy(), t_cal["cible"].to_numpy()
    w, b = poids(t_train, ytr), blocs(t_train)
    membres = {"logistique": Logistique(), "foret": ForetBlocs(False, n_arbres), "extra_trees": ForetBlocs(True, n_arbres),
               "lightgbm": GBM()}
    out = {}
    for nom, m in membres.items():
        m.fit(Xtr, ytr, w, b)
        cal = Calibre().fit(m.predict_proba1(Xca), yca)
        out[nom] = {"val": cal(m.predict_proba1(Xva)), "cal": cal(m.predict_proba1(Xca)),
                    "train_brut": m.predict_proba1(Xtr)}
    trio = ["foret", "extra_trees", "lightgbm"]
    pv = np.vstack([out[k]["val"] for k in trio])
    out["vote_souple"] = {"val": pv.mean(0), "desaccord": pv.max(0) - pv.min(0),
                          "cal": np.vstack([out[k]["cal"] for k in trio]).mean(0)}
    return out
