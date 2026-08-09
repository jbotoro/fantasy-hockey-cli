# Fantasy Hockey CLI

A personal command-line tool for analyzing my own Yahoo Fantasy Hockey league.

## What it does

- Weekly matchup predictions and category analysis for my team
- Waiver-wire pickup and streaming recommendations
- Draft-day preparation (rankings, tiers, positional scarcity)
- Lineup optimization against my league's scoring categories

## Yahoo Fantasy Sports API usage

- **Read-only** access to a single league — my own
- Runs locally on my machine; no hosted service, no other users
- Authenticates via OAuth 2.0 with my own Yahoo account
- Respectful polling (~1 request/second with caching)

Fantasy data provided by [Yahoo Fantasy](https://sports.yahoo.com/fantasy/).

*Personal project — not affiliated with or endorsed by Yahoo.*
