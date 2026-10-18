"""Betting-coach knowledge base for the CFB predictor.

Each doc matches the shape vectorstore.upsert_documents expects:
    {"id": str, "text": str, "metadata": {...}}
"""

GUIDANCE_DOCS = [
    {
        "id": "guidance:implied-probability",
        "text": (
            "Odds can be converted into the probability they imply. For American odds, a "
            "favorite at -110 implies 110 / (110 + 100) = 52.4%, and an underdog at +150 "
            "implies 100 / (150 + 100) = 40%. A bet only makes money over time if the true "
            "chance of winning is higher than the implied probability. That is why the first "
            "question about any bet is not 'who will win?' but 'is the price better than the "
            "real chance?'. At standard -110 odds, a bettor needs to win about 52.4% of the "
            "time just to break even."
        ),
        "metadata": {"type": "betting_guidance", "topic": "implied_probability"},
    },
    {
        "id": "guidance:vig",
        "text": (
            "Sportsbooks build a margin, called the vig or juice, into every line. If both "
            "sides of a spread are priced at -110, the implied probabilities are 52.4% each, "
            "which add up to about 104.8% instead of 100%. That extra 4.8 points is the "
            "book's built-in edge, roughly 4.5% of the money wagered when action is balanced. "
            "It is the reason an even 50/50 bettor loses money over time, and why a bettor "
            "has to beat the vig, not just the opposing team, to profit."
        ),
        "metadata": {"type": "betting_guidance", "topic": "vig"},
    },
    {
        "id": "guidance:expected-value",
        "text": (
            "Expected value (EV) is the average result of a bet if it could be repeated many "
            "times: EV = (chance of winning x profit) - (chance of losing x stake). At -110 "
            "you risk $110 to win $100. If the true win probability were 55%, EV = 0.55 x "
            "$100 - 0.45 x $110 = $5.50, about 5% of the stake. If the true probability is "
            "50%, EV = 0.50 x $100 - 0.50 x $110 = -$5, which is negative. A positive-EV bet "
            "can still lose and a negative-EV bet can still win, so EV describes the quality "
            "of the decision, not the outcome of one game. The catch is that the true "
            "probability is never known, only estimated, and that estimate is the weakest "
            "link."
        ),
        "metadata": {"type": "betting_guidance", "topic": "expected_value"},
    },
    {
        "id": "guidance:model-edge",
        "text": (
            "A model's predicted score differing from the betting line does not by itself "
            "mean there is a profitable bet. Betting lines already reflect injuries, "
            "matchups, public information, and the money of many sharp bettors, so they are "
            "hard to beat. When a model disagrees with the market by a lot, the likelier "
            "explanations are missing data, stale inputs, or model error, and the right "
            "first step is to check those. Treat a model's edge as an uncertain estimate, "
            "shrink it toward the market, and be skeptical of any model that claims large, "
            "frequent edges. Real edges are usually small."
        ),
        "metadata": {"type": "betting_guidance", "topic": "model_edge"},
    },
    {
        "id": "guidance:kelly",
        "text": (
            "The Kelly criterion is a formula for the bet size that maximizes long-run "
            "bankroll growth given a known edge: f = (b*p - q) / b, where p is the win "
            "probability, q = 1 - p, and b is the net payout per dollar risked. At -110 "
            "(b is about 0.91) with a true win probability of 55%, full Kelly is about 5.5% "
            "of the bankroll. In practice it is dangerous because it assumes p is known "
            "exactly. If the real probability is only 52.4% (break-even at -110), the right "
            "bet is zero. Because model probabilities are noisy and often overconfident, "
            "bettors who use Kelly typically use a fraction of it, such as half or a "
            "quarter, and many simply use small flat units instead."
        ),
        "metadata": {"type": "betting_guidance", "topic": "kelly_criterion"},
    },
    {
        "id": "guidance:bankroll",
        "text": (
            "Bankroll management means deciding in advance how much money is set aside for "
            "betting and how much any single bet can risk. Common guidance is to bet only "
            "money you can afford to lose entirely, to keep each bet to a small share of the "
            "bankroll (often 1% to 2% when using flat units), and never to raise stakes to "
            "win back losses. Fixed unit sizes keep a few bad results from wiping out the "
            "bankroll and stop emotions from setting the stake. A betting bankroll is a "
            "budget for entertainment spending, not an income source."
        ),
        "metadata": {"type": "betting_guidance", "topic": "bankroll"},
    },
    {
        "id": "guidance:variance",
        "text": (
            "Short-term results in betting are dominated by luck. Even a bettor with a real "
            "55% win rate, which would be an exceptional long-run record, will finish a "
            "100-bet stretch below the 52.4% break-even mark roughly three times in ten, "
            "because the typical swing in wins over 100 bets is about 5 either way. A single "
            "weekend, or even a full season of picks, says very little about whether a model "
            "or a bettor is actually good. Judge the process (prices, reasoning, sizing) over "
            "hundreds of bets, not by whether last Saturday's picks won."
        ),
        "metadata": {"type": "betting_guidance", "topic": "variance"},
    },
    {
        "id": "guidance:line-shopping-clv",
        "text": (
            "Line shopping means comparing prices across sportsbooks before betting, since "
            "the same side can be offered at -105 at one book and -115 at another, and small "
            "price differences add up over many bets. Closing line value (CLV) compares the "
            "price a bettor got with the final price just before kickoff. If the line tends "
            "to move in your favor after you bet, that suggests you are spotting information "
            "before the market does, and it is considered a better short-run signal of skill "
            "than win-loss results, which are noisy. Consistently getting worse prices than "
            "the closing line is a warning sign."
        ),
        "metadata": {"type": "betting_guidance", "topic": "line_shopping_clv"},
    },
    {
        "id": "guidance:parlays",
        "text": (
            "A parlay combines several bets into one that pays only if every leg wins. The "
            "payout looks attractive, but the sportsbook's margin compounds with each leg. "
            "Two bets at -110 typically pay about +264 as a parlay, while two true 50/50 "
            "outcomes would fairly pay +300. Parlays also tempt bettors toward long shots and "
            "correlated legs. Because the house edge on parlays is generally much larger "
            "than on single bets, they are one of the least favorable ways to bet, and a "
            "model-driven approach should rarely suggest them."
        ),
        "metadata": {"type": "betting_guidance", "topic": "parlays"},
    },
    {
        "id": "guidance:behavioral-traps",
        "text": (
            "Common mental traps in betting include chasing losses (raising stakes to win "
            "back money), confirmation bias (only noticing information that supports the "
            "pick), overconfidence after a winning streak, betting on a favorite team out of "
            "loyalty, and recency bias (overreacting to the last game). Good habits are to "
            "decide the stake before looking at results and to write down the reason for "
            "each bet. If a bet feels urgent, emotional, or like a way to fix a bad week, "
            "that is the moment to stop."
        ),
        "metadata": {"type": "betting_guidance", "topic": "behavioral_traps"},
    },
    {
        "id": "guidance:cfb-specifics",
        "text": (
            "College football is harder to model than it looks. Teams play only about 12 to "
            "16 games a season, so there is little data; rosters change heavily from year to "
            "year through the transfer portal and graduation; and the gap between the top "
            "and bottom of FBS creates very large point spreads and lopsided games where "
            "backups play late. A model trained on a few seasons of limited data can look "
            "more accurate than it is. Quarterback injuries and lineup changes can move a "
            "line a lot. Treat early-season predictions with extra caution, since there is "
            "the least current-season information."
        ),
        "metadata": {"type": "betting_guidance", "topic": "cfb_specifics"},
    },
    {
        "id": "guidance:bet-types-and-key-numbers",
        "text": (
            "Common college football bets include the point spread (the favorite must win by "
            "more than the spread), the moneyline (a straight pick of the winner, with prices "
            "that reflect the favorite and underdog), and the total (over or under the "
            "combined points). Spread bets are usually priced near -110. Final margins "
            "cluster around certain numbers, especially 3 and 7, so a half point can matter "
            "(for example -3 versus -3.5). When comparing a model's predicted score to a "
            "line, put both in the same terms (predicted margin versus the spread, predicted "
            "total versus the over/under) before drawing conclusions."
        ),
        "metadata": {"type": "betting_guidance", "topic": "bet_types"},
    },
    {
        "id": "guidance:responsible-gambling",
        "text": (
            "Betting should be entertainment with a fixed budget, not a way to make money or "
            "solve financial problems. Set deposit and time limits before you start, never "
            "bet money needed for bills, tuition, or rent, and take regular breaks. Warning "
            "signs of a gambling problem include betting more than planned, chasing losses, "
            "hiding betting from others, borrowing to bet, or feeling anxious or irritable "
            "when not betting. In the US, the National Council on Problem Gambling Helpline "
            "(1-800-MY-RESET) offers free support around the clock. Most US states require "
            "bettors to be 21 or older, and legality varies by state."
        ),
        "metadata": {"type": "betting_guidance", "topic": "responsible_gambling"},
    },
    {
        "id": "guidance:passing-is-valid",
        "text": (
            "Not betting is a legitimate and often the best decision. If the model's "
            "prediction is close to the market line, the edge after the vig is nil, or the "
            "data behind the prediction is thin or stale, the honest conclusion is that "
            "there is no bet here. Most games do not offer a real edge, and a good process "
            "produces fewer bets, not more. A coach should present 'pass' as a skilled "
            "outcome rather than a failure to find a pick."
        ),
        "metadata": {"type": "betting_guidance", "topic": "passing"},
    },
    {
        "id": "guidance:scope-and-disclaimer",
        "text": (
            "This tool is an educational class project that compares a statistical model's "
            "predictions with published betting lines. It is not betting, financial, or "
            "legal advice, and its predictions have not been shown to beat the betting "
            "market. The explanations here are meant to help someone understand how odds, "
            "probabilities, and risk work, not to tell anyone what to wager or how much. "
            "Anyone who bets should do so only where it is legal, only if they are of legal "
            "age, and only with money they can afford to lose."
        ),
        "metadata": {"type": "betting_guidance", "topic": "disclaimer"},
    },
]


def ingest_guidance() -> int:
    """Embed and upsert the guidance docs into Qdrant. Safe to re-run."""
    from . import vectorstore

    return vectorstore.upsert_documents(GUIDANCE_DOCS)
