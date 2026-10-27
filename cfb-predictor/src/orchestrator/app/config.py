import os

QDRANT_URL = os.getenv("QDRANT_URL", "http://vector-db:6333")
ETL_URL = os.getenv("ETL_URL", "http://etl-worker:8001")
REGRESSION_URL = os.getenv("REGRESSION_URL", "http://regression-service:8002")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
COLLECTION = "cfb_stats"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
GCS_BUCKET = os.getenv("GCS_BUCKET", "")           # empty = save plans to PLANS_DIR instead
PLANS_DIR = os.getenv("PLANS_DIR", "/app/plans")
DATA_DIR = os.getenv("DATA_DIR", "/app/data")       # the ETL's complete_df.csv and data_version.json
# Std dev of a college football final margin vs. a good prediction (tuned model performance)
# This value is used to calculate moneyline (EV)
# MARGIN_SD = 3.8

# Std dev of the actual final margin around a pre-game prediction. College football
# margins vs. even the closing line have a std dev of roughly 15 points.
MARGIN_SD = 15.0
# The regression has no home/away feature. On the week-9 2026 slate its margins ran
# 3.2 points below the market's on average, so add home-field points (not at neutral sites).
HOME_FIELD_PTS = 3.0
# Weight on the model when blending its win probability with the market's (0 = trust
# the market, 1 = trust the model). The model hasn't been back-tested, so stay modest.
MODEL_WEIGHT = 0.5
# CFBD lines don't include spread prices; assume the standard -110.
SPREAD_PRICE = -110
