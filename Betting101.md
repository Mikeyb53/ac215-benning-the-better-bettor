Both the home spread and away spread prices are negative because sportsbooks build a commission—known as the **vig**, **vigorish**, or **juice**—directly into the payout odds.

---

### 1. The Spread vs. The Price (Vig)

To understand why both sides are negative, separate the **point handicap** from the **payout price**:

$$\text{Alabama } -7.5 \quad (-110) \quad \text{vs.} \quad \text{Auburn } +7.5 \quad (-110)$$

* **The Point Spread** ($-7.5$ vs $+7.5$): This balances the **on-field matchup**. Alabama gives $7.5$ points, making the chance of either team covering close to a $50/50$ coin flip.
* **The Spread Price** ($-110$ on both sides): This represents the **payout odds** (American odds format). A negative sign on a price means **how much money you must risk to make $100 in profit**:
* At $-110$, you must bet **$110** to make **$100** in profit (or $11 to win $10).



---

### 2. Why Isn't It $+100$ (Even Money) on Both Sides?

In a perfectly fair, no-fee market on a $50/50$ outcome:

* You would risk $100 to win $100 ($+100$ odds).
* If Person A bets $100 on Alabama and Person B bets $100 on Auburn, the sportsbook collects $200 total, pays $200 to the winner, and makes $0 profit.

Because sportsbooks operate as a business, they charge a fee for taking the action by setting the price on both sides to **$-110$**:

1. Bettor A wagers **$110** on Alabama $-7.5$.
2. Bettor B wagers **$110** on Auburn $+7.5$.
3. The sportsbook collects **$220** in total wagers.
4. Alabama covers. The sportsbook returns Bettor A's $110 stake plus **$100** in profit ($210 total).
5. The sportsbook keeps the remaining **$10** as profit without taking on risk.

---

### 3. Mathematical Implied Probability

Converting American odds to implied probability reveals the sportsbook's built-in fee:

$$\text{Implied Probability} = \frac{\vert{}\text{Odds}\vert{}}{\vert{}\text{Odds}\vert{} + 100}$$

For standard $-110$ odds:


$$\frac{110}{110 + 100} = \frac{110}{210} \approx 52.38\%$$

Adding both sides together:


$$52.38\% + 52.38\% = 104.76\%$$

The **$4.76\%$** overage above $100\%$ represents the sportsbook's profit margin (house edge). To break even over time betting standard $-110$ spread lines, a model or bettor must win **$52.38\%$** of their bets.

**H2H** stands for **Head-to-Head**, which is widely referred to as the **Moneyline** in American sports betting.

Unlike a spread bet (where a team must win by a certain number of points), an **H2H/moneyline bet is simply picking who wins the game outright.**

Because there is no point handicap to balance the matchup, the **H2H prices (odds)** vary drastically based on how heavily one team is favored over the other.

---

### 1. Understanding H2H Prices: Plus (+) vs. Minus (-)

H2H prices use standard American odds based on a baseline of **$100**:

```
Georgia (Home)   H2H Price: -300  (Heavy Favorite)
Auburn (Away)    H2H Price: +240  (Underdog)

```

#### Negative H2H Price (The Favorite: $-300$)

* **What it means:** The team is expected to win. The negative number tells you **how much money you must risk to make $100 in profit**.
* **In this example:** You must risk **$300** on Georgia to profit **$100** (total return = $400).
* The larger the negative number (e.g., $-800$ vs $-150$), the bigger the favorite and the less profit you make per dollar risked.

#### Positive H2H Price (The Underdog: $+240$)

* **What it means:** The team is expected to lose. The positive number tells you **how much profit you win on a $100 bet**.
* **In this example:** A **$100** bet on Auburn wins **$240** in profit (total return = $340).
* The larger the positive number (e.g., $+600$ vs $+120$), the bigger the underdog and the higher the potential payout.

---

### 2. Converting H2H Odds to Implied Probability

For machine learning models or quantitative analysis, American H2H prices are converted into **implied win probabilities**:

#### Favorite Formula (Negative Odds)

$$\text{Implied Probability} = \frac{\vert{}\text{Odds}\vert{}}{\vert{}\text{Odds}\vert{} + 100}$$

$$\text{Georgia (-300)} = \frac{300}{300 + 100} = \frac{300}{400} = 75.0\%$$

#### Underdog Formula (Positive Odds)

$$\text{Implied Probability} = \frac{100}{\text{Odds} + 100}$$

$$\text{Auburn (+240)} = \frac{100}{240 + 100} = \frac{100}{340} = 29.41\%$$

---

### 3. The Bookmaker Vig in H2H Markets

Adding the implied probabilities together yields:


$$75.0\% + 29.41\% = 104.41\%$$

The **$4.41\%$** above $100\%$ is the sportsbook's **vig** (profit margin).

To calculate the "fair" probability (the actual market-implied chance of Georgia winning without the sportsbook's fee), normalize both sides:

$$\text{Fair Win Prob (Georgia)} = \frac{75.0\%}{104.41\%} \approx 71.83\%$$

---

### Summary Comparison: Spread vs. H2H

| Metric | Point Spread Market | H2H / Moneyline Market |
| --- | --- | --- |
| **What you bet on** | Margin of victory (e.g., $-7.5$ points) | Outright game winner |
| **Spread Value** | Moves (e.g., $-3.5$, $-7.0$, $-10.5$) | N/A (Handicap is $0$) |
| **Price / Odds Format** | Usually close to $-110$ / $-110$ | Scaled (e.g., $-400$ / $+310$) |
| **Primary Use in ML** | Predicts expected score margin | Predicts raw win/loss probability |