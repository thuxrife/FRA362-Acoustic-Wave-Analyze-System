"""
Shared Custom Scikit-Learn Transformers for FRA362 Acoustic ML Pipelines.
========================================================================
Kept in a dedicated importable module so `joblib.load()` cleanly deserializes
Set D (`CorrelationFilter` / `CorrelationFilterReg`) pipelines exported from
the teammate's notebooks.
"""

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.feature_selection import f_classif, f_regression


class CorrelationFilter(BaseEstimator, TransformerMixin):
    """Keep the most class-informative feature of every group of highly correlated features.
    1) Rank features by ANOVA F (`f_classif`) on the data given to `fit()`.
    2) Keep a feature only if its |r| with every already-kept feature is below `threshold`.
    """

    def __init__(self, threshold: float = 0.90):
        self.threshold = threshold

    def fit(self, X, y):
        Xa = np.asarray(X, dtype=float)
        f, _ = f_classif(Xa, y)
        order = np.argsort(-np.nan_to_num(f))
        corr = np.abs(np.corrcoef(Xa, rowvar=False))
        kept = []
        for j in order:
            if all(corr[j, k] < self.threshold for k in kept):
                kept.append(j)
        self.keep_idx_ = np.sort(np.array(kept, dtype=int))
        self.f_scores_ = f
        return self

    def transform(self, X):
        if isinstance(X, pd.DataFrame):
            return X.iloc[:, self.keep_idx_]
        return np.asarray(X)[:, self.keep_idx_]


class CorrelationFilterReg(BaseEstimator, TransformerMixin):
    """Regression variant of CorrelationFilter using `f_regression`."""

    def __init__(self, threshold: float = 0.90):
        self.threshold = threshold

    def fit(self, X, y):
        Xa = np.asarray(X, dtype=float)
        f, _ = f_regression(Xa, y)
        order = np.argsort(-np.nan_to_num(f))
        corr = np.abs(np.corrcoef(Xa, rowvar=False))
        kept = []
        for j in order:
            if all(corr[j, k] < self.threshold for k in kept):
                kept.append(j)
        self.keep_idx_ = np.sort(np.array(kept, dtype=int))
        self.f_scores_ = f
        return self

    def transform(self, X):
        if isinstance(X, pd.DataFrame):
            return X.iloc[:, self.keep_idx_]
        return np.asarray(X)[:, self.keep_idx_]
