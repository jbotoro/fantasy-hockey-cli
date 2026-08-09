# Fantasy Hockey CLI

Your AI-powered assistant for dominating Yahoo Fantasy Hockey.

Get smart recommendations for pickups, streaming picks, waiver wire adds, and matchup predictions - all powered by your actual Yahoo Fantasy team data and real NHL schedules.

---

## Quick Start

```bash
# Activate the environment
source venv/bin/activate

# Check your matchup prediction
fantasy-hockey matchup predict

# Get pickup recommendations
fantasy-hockey pickups recommend

# Find streaming options
fantasy-hockey stream analyze
```

**First time?** See [Installation](#installation) below.

---

## What Can It Do?

| Feature | Description |
|---------|-------------|
| **Matchup Predictions** | Category-by-category projections with confidence scores |
| **Pickup Recommendations** | Smart picks targeting what YOU need this week |
| **Streaming Analysis** | Best short-term adds based on remaining schedule |
| **Waiver Rankings** | Overall value rankings for all available players |
| **Category Insights** | Which categories to prioritize in your matchup |
| **Monte Carlo Simulation** | 1,000+ simulations for exact win probability |

---

## Commands

### Matchup Analysis

#### `fantasy-hockey matchup predict`
See who's projected to win each category this week.

```
$ fantasy-hockey matchup predict

Matchup: Your Team vs Opponent
Week 14 (Dec 30 - Jan 5)

Category Predictions:
  G     You: 12.3   Opp: 10.1   YOU WIN   72% confidence
  A     You: 18.5   Opp: 19.2   OPP WINS  58% confidence
  HIT   You: 95.0   Opp: 82.4   YOU WIN   85% confidence
  ...

Overall: 7-5-1 projected (Your favor)
```

**What it tells you:** Which categories you're likely to win/lose and how confident the prediction is. Focus on categories with 50-70% confidence - those are the swing categories.

#### `fantasy-hockey matchup simulate`
Run 1,000+ simulations for exact win probability.

```bash
fantasy-hockey matchup simulate
fantasy-hockey matchup simulate --iterations 5000  # More accuracy
```

**What it tells you:** Your exact win probability based on statistical variance.

---

### Pickup Recommendations

#### `fantasy-hockey pickups recommend`
Get smart pickup recommendations based on YOUR matchup.

```
$ fantasy-hockey pickups recommend

Matchup Context:
  Losing: PIM, PPP, SV
  Close: HIT, A, SV%
  Opponent weak in: G, SOG

Top Recommendations:
  1. Jordan Staal (CAR - C)     3 games   Score: 1.42
     Why: Perfect for PIM (you're losing), strong HIT

  2. Ian Cole (UTA - D)         3 games   Score: 1.26
     Why: Elite PIM producer
```

**What it tells you:** Who to pick up and WHY they help your specific matchup this week.

```bash
# Filter options
fantasy-hockey pickups recommend --position C      # Centers only
fantasy-hockey pickups recommend --top-n 15        # More results
fantasy-hockey pickups recommend --count 100       # Analyze more players
```

---

### Streaming Analysis

#### `fantasy-hockey stream analyze`
Find the best streaming picks for the rest of the week.

```
$ fantasy-hockey stream analyze

Rest of week (3 days remaining):

Top Streaming Picks:
  1. Jordan Staal    C   3 games   Value: 0.87
  2. Nick Foligno    C   3 games   Value: 0.72
  3. Ian Cole        D   3 games   Value: 0.68

Drop candidates: Landeskog, Peterka (0 games left)
```

**What it tells you:** Who has the most games remaining and best value for streaming.

```bash
fantasy-hockey stream analyze --days 14            # Look ahead further
fantasy-hockey stream analyze --category HIT       # Focus on specific stat
```

---

### Waiver Rankings

#### `fantasy-hockey waiver rank`
Rank all available free agents by overall value.

```
$ fantasy-hockey waiver rank

Top 25 Free Agents:
  1. Anze Kopitar      LA   C   Value: 0.54
  2. Ryan Nugent-Hop.  EDM  C   Value: 0.48
  3. Tyler Seguin      DAL  C   Value: 0.42
```

**What it tells you:** Who has the best overall fantasy value among free agents (not matchup-specific).

```bash
fantasy-hockey waiver rank --position D            # Defensemen only
fantasy-hockey waiver rank --top-n 50              # More results
```

---

### Category Insights

#### `fantasy-hockey insights categories`
See which categories matter most in your current matchup.

```
$ fantasy-hockey insights categories

Categories to Prioritize:
  HIT: Very close + valuable (importance: 0.83)
  SV%: Close + easy to swing (importance: 0.79)
  PPP: Losing a valuable category (importance: 0.78)

Most Scarce (harder to find on waivers):
  FW (0.95), SHO (0.90), BLK (0.85)

Strategy:
  - Focus pickups on HIT and PPP
  - You're safe in G and SOG
  - SV% is close - one goalie start could swing it
```

**What it tells you:** Which categories deserve your attention and which are safe to ignore.

---

### Cache Management

#### `fantasy-hockey cache status`
View cache settings and freshness.

#### `fantasy-hockey cache clear`
Force fresh data from APIs.

```bash
fantasy-hockey cache clear                         # Clear all (with prompt)
fantasy-hockey cache clear --type free_agents      # Clear specific type
fantasy-hockey cache clear --force                 # Skip confirmation
```

**When to clear:**
- After making waiver claims → clear `free_agents`
- If data seems stale → clear `games_played`
- Starting a new week → clear all for fresh start

---

## Weekly Workflow

### Monday Morning
```bash
fantasy-hockey matchup predict       # See the week ahead
fantasy-hockey insights categories   # What to prioritize
fantasy-hockey pickups recommend     # Who to grab
```

### Midweek (Tue-Wed)
```bash
fantasy-hockey waiver rank           # Plan waiver claims
fantasy-hockey stream analyze        # Find streamers
```

### Weekend (Thu-Sun)
```bash
fantasy-hockey matchup predict       # Updated predictions
fantasy-hockey stream analyze        # Final adjustments
```

---

## Installation

### Requirements
- Python 3.10+
- Yahoo Fantasy Hockey league

### Step 1: Install Dependencies
```bash
cd fantasy-hockey-cli
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Step 2: Set Up Yahoo API
1. Go to https://developer.yahoo.com/apps/
2. Create an app with:
   - Application Type: **Web Application**
   - Redirect URI: `http://localhost:8000/callback`
   - API Permissions: Fantasy Sports - Read

3. Create `.env` file:
```bash
cp .env.example .env
# Edit .env with your Client ID and Secret
```

### Step 3: Authenticate
```bash
fantasy-hockey auth login
# Browser opens -> sign in -> approve access
```

---

## Troubleshooting

### "Not authenticated" error
```bash
fantasy-hockey auth login
```

### "No leagues found"
Sign in with the correct Yahoo account:
```bash
fantasy-hockey auth logout
fantasy-hockey auth login
```

### Commands are slow
First run fetches fresh data (5-10 sec). Subsequent runs use cache (2-3 sec).

### Wrong team showing
Edit team name in `src/fantasy_hockey/services/yahoo_data_service.py:48`

---

## FAQ

**Does this work with ESPN/CBS?**
No, Yahoo Fantasy Hockey only.

**Can it set my lineup automatically?**
Not yet - currently read-only.

**What categories are supported?**
- Skaters: G, A, PTS, +/-, PIM, PPG, PPA, PPP, SOG, HIT, BLK
- Goalies: W, SV, SV%, SHO

**How do I update?**
```bash
git pull origin main
pip install -r requirements.txt
```

---

## Command Quick Reference

```bash
# Core workflow
fantasy-hockey matchup predict       # Matchup prediction
fantasy-hockey matchup simulate      # Monte Carlo sim
fantasy-hockey pickups recommend     # Smart pickups
fantasy-hockey stream analyze        # Streaming picks
fantasy-hockey waiver rank           # All FA rankings
fantasy-hockey insights categories   # Category analysis

# Options (work with most commands)
--position C                         # Filter by position
--top-n 20                           # More results
--sample                             # Use sample data (testing)

# Auth & maintenance
fantasy-hockey auth login            # Connect to Yahoo
fantasy-hockey auth status           # Check connection
fantasy-hockey cache clear           # Fresh data
fantasy-hockey test-yahoo            # Test API connection
```

---

## Yahoo Fantasy Sports API usage

- **Read-only** access to a single league — my own
- Runs locally; no hosted service, no other users
- OAuth 2.0 with my own Yahoo account; respectful polling (~1 request/second with caching)

Fantasy data provided by [Yahoo Fantasy](https://sports.yahoo.com/fantasy/).

*Personal project — not affiliated with or endorsed by Yahoo.*

