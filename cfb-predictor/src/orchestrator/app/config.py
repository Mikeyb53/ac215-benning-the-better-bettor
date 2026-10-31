import os

QDRANT_URL = os.getenv("QDRANT_URL", "http://vector-db:6333")
ETL_URL = os.getenv("ETL_URL", "http://etl-worker:8001")
REGRESSION_URL = os.getenv("REGRESSION_URL", "http://regression-service:8002")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
# Optional: recent team news from Exa. Leave EXA_API_KEY unset to skip the news lookup
EXA_API_KEY = os.getenv("EXA_API_KEY")
EXA_NEWS_DAYS = int(os.getenv("EXA_NEWS_DAYS", "7"))
COLLECTION = "cfb_stats"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
# Std dev of a college football final margin vs. a good prediction (tuned model performance)
# This value is used to calculate moneyline (EV)
MARGIN_SD = 3.8
