"""et.py scrapes and merges 3 datatables from collegefootballdata.com
data is returned as a dataframe named complete_df"""

import os
import time

import pandas as pd
import requests

# 1. Configuration & External Environment Extraction
CFBD_API_KEY = os.getenv("CFBD_API_KEY")
if not CFBD_API_KEY:
    raise ValueError("CRITICAL: CFBD_API_KEY environmental variable is missing!")

CURRENT_SEASON = 2026
CFBD_TIMEOUT = 60      # seconds; a whole season of game stats can take CFBD a while to send
CFBD_ATTEMPTS = 3


def cfbd_get(url, headers, params):
    """requests.get with a longer timeout and a few retries, so one slow or failed CFBD
    response doesn't sink the whole scrape. Returns the last response for the caller to check."""
    for attempt in range(1, CFBD_ATTEMPTS + 1):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=CFBD_TIMEOUT)
            if response.status_code < 500 or attempt == CFBD_ATTEMPTS:
                return response
            problem = f'status code {response.status_code}'
        except requests.exceptions.RequestException as e:
            if attempt == CFBD_ATTEMPTS:
                raise
            problem = str(e)
        print(f'CFBD request to {url} failed ({problem}); retrying in {5 * attempt}s '
              f'(attempt {attempt} of {CFBD_ATTEMPTS})')
        time.sleep(5 * attempt)

# Pull Table 1: Advanced Team Stats Aggregated by Game
def get_season_advanced_stats_api(year: int = 2026):
    url = 'https://api.collegefootballdata.com/stats/game/advanced'
    headers = {
        'Authorization': f'Bearer {CFBD_API_KEY}',
        'accept': 'application/json'
    }
    params = {
        'year': year
    }
    try:
        response = cfbd_get(url, headers, params)
        if response.status_code == 200:
            print('CFBD Table 1 Successfully Downloaded')
            df_table_1 = pd.DataFrame(response.json())

            # Flatten the nested 'offense' and 'defense' dictionaries:
            offense_flat = pd.json_normalize(df_table_1['offense']).add_prefix('Offense_')
            defense_flat = pd.json_normalize(df_table_1['defense']).add_prefix('Defense_')

            # Drop the original nested columns and join the newly flattened columns
            df_table_1 = df_table_1.drop(columns = ['offense', 'defense']).join([offense_flat, defense_flat])

            # Correct Columns Names to Match Regression Models:
            correct_col_names = [
                'GameId', 'Season', 'SeasonType', 'Week', 'Team', 'Opponent',
                'Offense Plays', 'Offense Drives', 'Offense Ppa', 'Offense TotalPPA',
                'Offense SuccessRate', 'Offense Explosiveness', 'Offense PowerSuccess',
                'Offense StuffRate', 'Offense LineYards', 'Offense LineYardsTotal',
                'Offense SecondLevelYards', 'Offense SecondLevelYardsTotal',
                'Offense OpenFieldYards', 'Offense OpenFieldYardsTotal',
                'Offense StandardDowns Ppa', 'Offense StandardDowns SuccessRate',
                'Offense StandardDowns Explosiveness', 'Offense PassingDowns Ppa',
                'Offense PassingDowns SuccessRate',
                'Offense PassingDowns Explosiveness', 'Offense RushingPlays Ppa',
                'Offense RushingPlays TotalPPA', 'Offense RushingPlays SuccessRate',
                'Offense RushingPlays Explosiveness', 'Offense PassingPlays Ppa',
                'Offense PassingPlays TotalPPA', 'Offense PassingPlays SuccessRate',
                'Offense PassingPlays Explosiveness', 'Defense Plays', 'Defense Drives',
                'Defense Ppa', 'Defense TotalPPA', 'Defense SuccessRate',
                'Defense Explosiveness', 'Defense PowerSuccess', 'Defense StuffRate',
                'Defense LineYards', 'Defense LineYardsTotal',
                'Defense SecondLevelYards', 'Defense SecondLevelYardsTotal',
                'Defense OpenFieldYards', 'Defense OpenFieldYardsTotal',
                'Defense StandardDowns Ppa', 'Defense StandardDowns SuccessRate',
                'Defense StandardDowns Explosiveness', 'Defense PassingDowns Ppa',
                'Defense PassingDowns SuccessRate',
                'Defense PassingDowns Explosiveness', 'Defense RushingPlays Ppa',
                'Defense RushingPlays TotalPPA', 'Defense RushingPlays SuccessRate',
                'Defense RushingPlays Explosiveness', 'Defense PassingPlays Ppa',
                'Defense PassingPlays TotalPPA', 'Defense PassingPlays SuccessRate',
                'Defense PassingPlays Explosiveness'
                ]

            for old_name, new_name in zip(df_table_1.columns, correct_col_names):
                df_table_1.rename(columns = {old_name: new_name}, inplace = True)

            return df_table_1
        else:
            print(f'CFBD API Error (Table 1): Received status code {response.status_code} - {response.text}')
            return pd.DataFrame()
    except Exception as e:
        print(f'Failed to fetch data from CFBD: {str(e)}')
        return pd.DataFrame()

# Pull Table 2: Historical Game Data:
def get_historical_game_data_api(year: int = 2026):
    url = 'https://api.collegefootballdata.com/games'
    headers = {
        'Authorization': f'Bearer {CFBD_API_KEY}',
        'accept': 'application/json'
    }
    params = {
        'year': year
    }
    try:
        response = cfbd_get(url, headers, params)
        if response.status_code == 200:
            print('CFBD Table 2 Successfully Downloaded')

            # Correct Columns Names to Match Regression Models:
            correct_col_names = [
                'Id', 'Season', 'Week', 'SeasonType', 'StartDate', 'StartTimeTBD',
                'Completed', 'NeutralSite', 'ConferenceGame', 'Attendance', 'VenueId',
                'Venue', 'HomeId', 'HomeTeam', 'HomeClassification', 'HomeConference',
                'HomePoints', 'HomeLineScores', 'HomePostgameWinProbability',
                'HomePregameElo', 'HomePostgameElo', 'AwayId', 'AwayTeam',
                'AwayClassification', 'AwayConference', 'AwayPoints', 'AwayLineScores',
                'AwayPostgameWinProbability', 'AwayPregameElo', 'AwayPostgameElo',
                'ExcitementIndex', 'Highlights', 'Notes', 'Playoff Competition',
                # 'Playoff Format', 'Playoff Round', 'Playoff RoundName',
                # 'Playoff BracketSlot', 'Playoff HomeSeed', 'Playoff AwaySeed',
                # 'Playoff BowlName', 
                ]
            df_table_2 = pd.DataFrame(response.json())
            for old_name, new_name in zip(df_table_2.columns, correct_col_names):
                df_table_2.rename(columns = {old_name: new_name}, inplace = True)

            return df_table_2
        else:
            print(f'CFBD API Error (Table 2): Received status code {response.status_code} - {response.text}')
            return pd.DataFrame()
    except Exception as e:
        print(f'Failed to fetch data from CFBD: {str(e)}')
        return pd.DataFrame()

# Pull Table 3: Team Predicted Points Added by Game
def get_ppa_game_data_api(year: int = 2026):
    url = 'https://api.collegefootballdata.com/ppa/games'
    headers = {
        'Authorization': f'Bearer {CFBD_API_KEY}',
        'accept': 'application/json'
    }
    params = {
        'year': year
    }
    try:
        response = cfbd_get(url, headers, params)
        if response.status_code == 200:
            print('CFBD Table 3 Successfully Downloaded')
            df_table_3 = pd.DataFrame(response.json())

            # Flatten the nested 'offense' and 'defense' dictionaries:
            offense_flat = pd.json_normalize(df_table_3['offense']).add_prefix('Offense ')
            defense_flat = pd.json_normalize(df_table_3['defense']).add_prefix('Defense ')

            # Drop the original nested columns and join the newly flattened columns
            df_table_3 = df_table_3.drop(columns = ['offense', 'defense']).join([offense_flat, defense_flat])

            # Correct Columns Names to Match Regression Models:
            correct_col_names = [
                'GameId', 'Season', 'Week', 'SeasonType', 'Team', 'Conference',
                'Opponent', 'Offense Overall', 'Offense Passing', 'Offense Rushing',
                'Offense FirstDown', 'Offense SecondDown', 'Offense ThirdDown',
                'Defense Overall', 'Defense Passing', 'Defense Rushing',
                'Defense FirstDown', 'Defense SecondDown', 'Defense ThirdDown', 
                ]

            for old_name, new_name in zip(df_table_3.columns, correct_col_names):
                df_table_3.rename(columns = {old_name: new_name}, inplace = True)
            return df_table_3

        else:
            print(f'CFBD API Error (Table 3): Received status code {response.status_code} - {response.text}')
            return pd.DataFrame()
    except Exception as e:
        print(f'Failed to fetch data from CFBD: {str(e)}')
        return pd.DataFrame()

def scrape_me_some_data(year: int = 2026):
    df_table_1 = get_season_advanced_stats_api(year)
    df_table_2 = get_historical_game_data_api(year)
    df_table_3 = get_ppa_game_data_api(year)

    # Each download returns an empty table when it fails; stop with a clear reason, not a KeyError
    for name, table in (('advanced game stats', df_table_1), ('games', df_table_2), ('game PPA', df_table_3)):
        if table.empty:
            raise RuntimeError(f'CFBD {name} download failed (the log above says why); try again in a minute')

    merged_df = pd.merge(
        df_table_1, df_table_3, 
        on = ['GameId', 'Team'], 
        suffixes = ('', '_metrics')
        )

    # Create a copy of merged_df:
    complete_df = merged_df.copy()

    # Prepare home and away points mapping to avoid slow nested loops:
    home_outcomes = df_table_2[['Id', 'HomeTeam', 'HomePoints']].rename(
        columns={'Id': 'GameId', 'HomeTeam': 'Team', 'HomePoints': 'points_scored'}
    )

    away_outcomes = df_table_2[['Id', 'AwayTeam', 'AwayPoints']].rename(
        columns={'Id': 'GameId', 'AwayTeam': 'Team', 'AwayPoints': 'points_scored'}
    )

    # Concatenate home and away lookups:
    outcomes_lookup = pd.concat([home_outcomes, away_outcomes], ignore_index = True)

    # Merge lookup back to complete_df on GameId and Team
    complete_df = pd.merge(
        complete_df,
        outcomes_lookup,
        on = ['GameId', 'Team'],
        how = 'left'
    )

    print('DataFrames Successfully Merged')

    # Export output data to path:
    complete_df.to_csv('/app/data/complete_df.csv', index=False)
    print('ETL sync completed and written to /app/data/complete_df.csv.')

    return complete_df
