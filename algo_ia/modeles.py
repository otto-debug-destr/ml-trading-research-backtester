"""Modèles et entraînement walk-forward (réentraînement chaque 1er janvier)."""
import numpy as np
import pandas as pd
import lightgbm as lgb
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, ExtraTreesClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer

from .variables import VARIABLES

EMBARGO_JOURS = 5
PARAMS_LGBM = dict(n_estimators=300, learning_rate=0.02, num_leaves=15, min_child_samples=200,
                   subsample=0.7, subsample_freq=1, colsample_bytree=0.7, reg_lambda=1.0,
                   random_state=42, verbose=-1, n_jobs=-1)


def _lgbm():
    return lgb.LGBMClassifier(**PARAMS_LGBM)


def _logit():
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                         LogisticRegression(C=0.1, max_iter=2000))


PARAMS_FORET = dict(n_estimators=500, min_samples_leaf=200, max_features="sqrt",
                    random_state=42, n_jobs=-1)


def _foret():
    """Forêt aléatoire (essai 2) : bagging d'arbres, 70 % des lignes par arbre."""
    return make_pipeline(SimpleImputer(strategy="median"),
                         RandomForestClassifier(bootstrap=True, max_samples=0.7, **PARAMS_FORET))


def _extra():
    """Extra Trees (essai 2) : seuils tirés au hasard, toutes les lignes par arbre."""
    return make_pipeline(SimpleImputer(strategy="median"),
                         ExtraTreesClassifier(bootstrap=False, **PARAMS_FORET))


FABRIQUES = {"lgbm": _lgbm, "logit": _logit, "foret": _foret, "extra": _extra}


def _X(df, avec_code):
    cols = VARIABLES if avec_code else [v for v in VARIABLES if v != "code_marche"]
    X = df[cols].astype(float).replace([np.inf, -np.inf], np.nan)
    if avec_code:
        X["code_marche"] = df["code_marche"].astype("category")
    return X


def walk_forward(table, annees, type_modele, table_test=None):
    """Pour chaque année A : entraîne sur table[Date < 1er janv. A - embargo], prédit table_test sur A.
    table_test par défaut = table. Retourne une Series de probabilités alignée sur table_test."""
    table_test = table if table_test is None else table_test
    proba = pd.Series(np.nan, index=table_test.index)
    avec_code = type_modele == "lgbm"
    for a in annees:
        debut = pd.Timestamp(f"{a}-01-01")
        fin = pd.Timestamp(f"{a + 1}-01-01")
        coupure = debut - pd.offsets.BDay(EMBARGO_JOURS)
        tr = table[(table.Date < coupure) & table.cible.notna()]
        # La cible de la dernière ligne d'entraînement regarde 2 jours plus loin : l'embargo
        # de 5 jours ouvrés garantit qu'elle s'arrête avant le 1er janvier.
        te_mask = (table_test.Date >= debut) & (table_test.Date < fin)
        if te_mask.sum() == 0 or len(tr) < 1000:
            continue
        m = FABRIQUES[type_modele]()
        Xtr = _X(tr, avec_code)
        Xte = _X(table_test[te_mask], avec_code)
        if avec_code:
            cats = sorted(set(Xtr.code_marche.cat.categories) | set(Xte.code_marche.cat.categories))
            Xtr["code_marche"] = Xtr.code_marche.cat.set_categories(cats)
            Xte["code_marche"] = Xte.code_marche.cat.set_categories(cats)
        m.fit(Xtr, tr.cible.astype(int))
        proba[te_mask] = m.predict_proba(Xte)[:, 1]
    return proba
