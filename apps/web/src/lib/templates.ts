/** Worked analyses for the Python page, each a query on the sample data and the code to run
 * on it. Python computes the numbers and writes the takeaway; chart() asks the page to draw. */
import type { Chart } from "./charts";

export type Template = { label: string; sql: string; code: string; chart: Chart["kind"] | null };

const TIPPED = `SELECT trip_distance, fare_amount, payment_type, tip_amount > 0 AS tipped
FROM taxi_trips WHERE trip_distance > 0 AND fare_amount > 0 LIMIT 5000`;

const SPLIT = `from sklearn.model_selection import train_test_split

X = df[["trip_distance", "fare_amount", "payment_type"]].fillna(0)
y = df["tipped"].astype(int)
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.3, random_state=0, stratify=y)`;

export const TEMPLATES: Template[] = [
  {
    label: "Describe a column",
    chart: "histogram",
    sql: "SELECT fare_amount FROM taxi_trips WHERE fare_amount BETWEEN 0 AND 100 LIMIT 5000",
    code: `import numpy as np

values = df["fare_amount"].dropna()
counts, edges = np.histogram(values, bins=30)
median = float(values.median())
chart("histogram", x_label="fare ($)", edges=edges.tolist(), counts=counts.tolist(), median=median,
      title=f"Half of {len(values):,} fares are \${median:,.2f} or less")
values.describe()`,
  },
  {
    label: "Compare two groups (t-test, chi-square)",
    chart: null,
    sql: `SELECT z.Borough AS borough, t.fare_amount AS fare, t.payment_type AS payment
FROM taxi_trips t JOIN taxi_zones z ON t.PULocationID = z.LocationID
WHERE z.Borough IN ('Manhattan', 'Queens') LIMIT 5000`,
    code: `from scipy import stats

names = sorted(df["borough"].unique())
groups = [df.loc[df["borough"] == name, "fare"].dropna() for name in names]
welch = stats.ttest_ind(*groups, equal_var=False)
print(f"Mean fare: {names[0]} {groups[0].mean():.2f}, {names[1]} {groups[1].mean():.2f}")
print(f"Welch's t-test: t = {welch.statistic:.2f}, p = {welch.pvalue:.3g}")
table = pd.crosstab(df["borough"], df["payment"])
chi = stats.chi2_contingency(table)
print(f"Payment type by borough, chi-square: {chi.statistic:.1f} on {chi.dof} df, p = {chi.pvalue:.3g}")
table`,
  },
  {
    label: "Fit a line (linear regression)",
    chart: "scatter",
    sql: `SELECT trip_distance, fare_amount FROM taxi_trips
WHERE trip_distance BETWEEN 0.1 AND 30 AND fare_amount BETWEEN 1 AND 150 LIMIT 5000`,
    code: `import statsmodels.api as sm

fit = sm.OLS(df["fare_amount"], sm.add_constant(df["trip_distance"])).fit()
slope, intercept = float(fit.params["trip_distance"]), float(fit.params["const"])
shown = df.sample(min(len(df), 400), random_state=0)  # all 5,000 would hide each other
chart("scatter", x_label="trip distance (miles)", y_label="fare ($)",
      points=shown[["trip_distance", "fare_amount"]].values.tolist(),
      line={"slope": slope, "intercept": intercept},
      title=f"Each mile adds about \${slope:.2f} to the fare (R² = {fit.rsquared:.2f}, {len(df):,} trips)")
fit.summary()`,
  },
  {
    label: "Classify (logistic regression)",
    chart: "confusion",
    sql: TIPPED,
    code: `from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix
${SPLIT}

model = LogisticRegression(max_iter=1000).fit(X_train, y_train)
predicted = model.predict(X_test)
accuracy = accuracy_score(y_test, predicted)
chart("confusion", labels=["no tip", "tip"], matrix=confusion_matrix(y_test, predicted).tolist(),
      title=f"Right on {accuracy:.0%} of {len(y_test):,} held-out trips")
dict(zip(X.columns, model.coef_[0].round(3)))`,
  },
  {
    label: "Five-second AutoML (FLAML)",
    chart: "confusion",
    sql: TIPPED,
    code: `from flaml import AutoML
from sklearn.metrics import accuracy_score, confusion_matrix
${SPLIT}

automl = AutoML()
automl.fit(X_train, y_train, task="classification", time_budget=5, estimator_list=["lgbm"],
           n_jobs=1, verbose=0)  # one thread: there are none to spare in the browser
predicted = automl.predict(X_test)
accuracy = accuracy_score(y_test, predicted)
chart("confusion", labels=["no tip", "tip"], matrix=confusion_matrix(y_test, predicted).tolist(),
      title=f"FLAML's best model ({automl.best_estimator}) is right on {accuracy:.0%} of {len(y_test):,} trips")
automl.best_config`,
  },
];
