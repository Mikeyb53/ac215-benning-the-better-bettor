"""predictor.py returns is passed dataframe complete_df and returns predicted scores
and a plot of probabalistic scores based on a monte carlo simulation.
"""

import os
import zlib
from functools import lru_cache

import numpy as np
import pandas as pd
import joblib
import matplotlib.pyplot as plt
from scipy.stats import norm

# Configure paths (assumes artifacts are loaded locally inside the container)
MODEL_DIR = os.getenv("MODEL_DIR", "./models/")
# On Cloud Run, MODEL_DIR is the pipeline's production folder and MODEL_FILE is model.joblib
GB_PATH = os.path.join(MODEL_DIR, os.getenv("MODEL_FILE", 'gradient_boosting_model.joblib'))


@lru_cache(maxsize=1)
def load_model():
    return joblib.load(GB_PATH)

class NotEnoughGames(ValueError):
    """Nothing to sample from yet: early in the season, a team's opponents so far may all be FCS
    teams, which have no rows in the data (backtest.sample_inputs skips these games too)."""


def team_prediction_builder(df: pd.DataFrame, team: str, opponent: str, n_samples: int = 500):
    # Seeded per matchup (like the backtest's generator), so the same game and data always give
    # the same prediction: /week and a later /predict agree, and results can be reproduced.
    rng = np.random.default_rng(zlib.crc32(f"{team}|{opponent}".encode()))
    # 'df' is the merged output of the downloads from collegefootballdata.com (for the current year only):
    exclude_cols = ['GameId', 'Season', 'SeasonType', 'Week', 'Opponent',
                    'Season_metrics', 'Week_metrics', 'SeasonType_metrics', 'Conference',
                    'Opponent_metrics', 'points_scored']

    # Filter features:
    features_df = df.drop(columns = [col for col in exclude_cols if col in df.columns])
    selected_features = features_df.columns[1:]

    # Create temporary df for offensive team:
    temp_df = df[df['Team'] == team][selected_features]

    # Create temporary df for defensive team:
    opposition_ids = df[df['Team'] == opponent]['GameId'].to_list()
    temp_df2 = df[(df['GameId'].isin(opposition_ids)) & (df['Team'] != opponent)][selected_features]
    if min(len(temp_df), len(temp_df2)) == 0:
        raise NotEnoughGames(f"Not enough FBS games yet to simulate {team} against {opponent}")

    # Calculate PDFs for each feature:
    team_model_inputs = {}
    for feature in selected_features:
        low = features_df[feature].min()
        high = features_df[feature].max()
        sd = features_df[feature].std()
        cum_pdf, x = 0, np.linspace(low, high, 100)
        for m, n in zip(temp_df.loc[:, feature], temp_df2.loc[:, feature], strict=False):
            pdf = norm.pdf(x, m, sd)
            pdf2 = norm.pdf(x, n, sd)
            cum_pdf = cum_pdf + pdf + pdf2
        samples = rng.choice(len(cum_pdf), n_samples, p = (cum_pdf / cum_pdf.sum()))
        team_model_inputs[feature] = x[samples]

    # Load GB Predictor:
    loaded_gb = load_model()
    print('Gradient Boosted Model Loaded Successfully...')
    # folder_path = '/content/drive/My Drive/AC215 Project/Regression_service/Models/'
    # loaded_gb = joblib.load(folder_path + 'gradient_boosting_model.joblib')

    preds = loaded_gb.predict(pd.DataFrame(team_model_inputs))

    return preds

def predict_matchup(df: pd.DataFrame, team_a: str, team_b: str):
    """Simulated score distributions for both teams, without building a plot."""
    preds_1 = team_prediction_builder(df, team = team_a, opponent = team_b)
    print(f'Prediction Distribution Generated: {team_a}')
    preds_2 = team_prediction_builder(df, team = team_b, opponent = team_a)
    print(f'Prediction Distribution Generated: {team_b}')
    return preds_1, preds_2

def build_matchup_distributions(df: pd.DataFrame, team_a: str, team_b: str, n_samples: int = 500):
    preds_1, preds_2 = predict_matchup(df, team_a, team_b)

# def build_matchup_distributions(df: pd.DataFrame, team_a: str, team_b: str, n_samples: int = 500):
    # preds_1 = team_prediction_builder(df, team = team_a, opponent = team_b)
    # print(f'Prediction Distribution Generated: {team_a}')
    # preds_2 = team_prediction_builder(df, team = team_b, opponent = team_a)
    # print(f'Prediction Distribution Generated: {team_b}')

    # Create Plot:
    fig, axes = plt.subplots(1, 2, figsize = (12, 6))
    axes = axes.flatten()
    plt.suptitle('Predicted Score Distributions', fontsize = 20)

    for i, preds, team in zip(range(2), [preds_1, preds_2], [team_a, team_b], strict=False):
        axes[i].hist(preds, bins = 35)
        axes[i].grid(axis = 'y', linestyle = '--')
        axes[i].set_xlabel('Predicted Points')
        axes[i].set_title(f'{team}')
        axes[i].plot([np.median(preds), np.median(preds)], [0, 30], color = 'r', linestyle = '--')
        axes[i].plot([np.quantile(preds, 0.25), np.quantile(preds, 0.25)], [0, 28], color = 'r', linestyle = '--')
        axes[i].plot([np.quantile(preds, 0.75), np.quantile(preds, 0.75)], [0, 28], color = 'r', linestyle = '--')
        axes[i].annotate(f'Predicted Score: {np.median(preds):.1f}', xy = [np.median(preds), 32], fontsize = 14)
        axes[i].annotate('50% Probability Range:', xy = [10, 36])
        axes[i].annotate(f'{np.quantile(preds, 0.25):.1f}', xy = [10, 33])
        axes[i].annotate(f'{np.quantile(preds, 0.75):.1f}', xy = [10, 30])
    axes[0].set_ylabel('Frequency')

    # Save output plot as an artifact:
    fig.savefig('predicted_matchup.png', dpi=300)

    return preds_1, preds_2, fig

if __name__ == "__main__":
    print('Regression Service Container ready to simulate matchups.')
    df = pd.read_csv("/app/data/current_season_metrics.csv")

    print('Simulating matchup distributions...')
    # Example execution targets passed into your function
    preds_1, preds_2, fig = build_matchup_distributions(df, 'Alabama', 'LSU')

    print("Simulation complete. Exiting cleanly.")
