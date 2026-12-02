"""Explicit model features, preprocessing, and a training-only shipping-mode baseline."""
from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.utils.validation import check_is_fitted


def feature_frame(records, spec):
    columns=spec["numeric_features"]+spec["categorical_features"]
    if len(columns)!=len(set(columns)):
        raise ValueError("Duplicate feature names")
    frame=pd.DataFrame.from_records(records)
    missing=set(columns)-set(frame.columns)
    if missing:
        raise ValueError("Missing model features: "+", ".join(sorted(missing)))
    frame=frame.loc[:,columns].copy()
    for name in spec["numeric_features"]:
        frame[name]=pd.to_numeric(frame[name],errors="raise")
        if np.isinf(frame[name].to_numpy(dtype=float)).any():
            raise ValueError("Infinite numeric feature")
    for name in spec["categorical_features"]:
        frame[name]=frame[name].astype(object).where(frame[name].notna(),np.nan)
    return frame


def preprocessor(spec):
    numeric=Pipeline([("impute",SimpleImputer(strategy="median")),
                      ("scale",StandardScaler())])
    categorical=Pipeline([("impute",SimpleImputer(strategy="most_frequent")),
                          ("encode",OneHotEncoder(handle_unknown="ignore",sparse_output=True))])
    return ColumnTransformer([("numeric",numeric,spec["numeric_features"]),
                              ("categorical",categorical,spec["categorical_features"])],
                             remainder="drop")


class ShippingModeClassifier(ClassifierMixin,BaseEstimator):
    """Smoothed empirical late-risk rates; unseen modes use the training prior."""
    def __init__(self,smoothing=10.0):
        self.smoothing=smoothing

    def fit(self,X,y):
        values=np.asarray(y,dtype=int)
        if len(values)!=len(X) or not len(values) or not set(values)<={0,1}:
            raise ValueError("Expected nonempty aligned binary targets")
        if self.smoothing<0:
            raise ValueError("Smoothing must be nonnegative")
        self.classes_=np.array([0,1])
        self.prior_=float(values.mean())
        grouped=pd.DataFrame({"mode":X["shipping_mode"].astype(str).to_numpy(),"target":values})
        stats=grouped.groupby("mode")["target"].agg(["sum","count"])
        self.rates_={str(name):float((r["sum"]+self.smoothing*self.prior_)/
                                    (r["count"]+self.smoothing)) for name,r in stats.iterrows()}
        self.n_features_in_=X.shape[1]
        return self

    def predict_proba(self,X):
        check_is_fitted(self,"rates_")
        positive=np.array([self.rates_.get(str(v),self.prior_) for v in X["shipping_mode"]])
        return np.column_stack([1-positive,positive])

    def predict(self,X):
        return (self.predict_proba(X)[:,1]>=0.5).astype(int)
