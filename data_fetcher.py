#!/usr/bin/env python3
"""Fetch live Kalshi portfolio data for the static dashboard.

Produces data.json with:
  - balance (live)
  - open_positions (with current market prices, P&L)
  - resting_orders
  - settled_trades (from journal)
  - coin_markets (9 coins' current YES/NO prices)
  - pnl_history (daily buckets)
"""

import json, os, sys, time
from collections import defaultdict
from datetime import datetime, timezone

# Add ChaosBot root to path for kalshi_auth import
sys.path.insert(0, "C:/Users/dejes/Documents/ChaosBot")
from kalshi_auth import rest_get, get_balance

COINS = ['BTC', 'ETH', 'SOL', 'XRP', 'DOGE', 'BNB', 'HYPE', 'ZEC', 'NEAR']
WORKSPACE = "C:/Users/dejes/Documents/ChaosBot/OPENCLAW/workspace"
JOURNAL_PATH = "C:/Users/dejes/Documents/ChaosBot/trade_journal.jsonl"
OUT_PATH = os.path.join(WORKSPACE, "data.json")


def fetch_balance():
    try:
        return round(get_balance(), 2)
    except Exception as e:
        print(f"[WARN] balance fetch failed: {e}", file=sys.stderr)
        return None


def fetch_positions():
    """Fetch open positions with settlement status."""
    try:
        data = rest_get('/portfolio/positions?limit=50&settlement_status=unsettled')
        return data.get('positions', data.get('events', []))
    except Exception as e:
        print(f"[WARN] positions fetch failed: {e}", file=sys.stderr)
        return []


def fetch_orders():
    """Fetch resting (open) orders."""
    try:
        data = rest_get('/portfolio/orders?status=resting&limit=50')
        return data.get('orders', [])
    except Exception as e:
        print(f"[WARN] orders fetch failed: {e}", file=sys.stderr)
        return []


def fetch_markets():
    """Fetch current market data for all 9 coins."""
    markets = {}
    for coin in COINS:
        try:
            data = rest_get(f'/markets?series_ticker=KX{coin}&status=open&limit=5')
            mkt_list = data.get('markets', [])
            if mkt_list:
                m = mkt_list[0]
                markets[coin] = {
                    'ticker': m.get('ticker', '?'),
                    'title': m.get('title', m.get('subtitle', '?')),
                    'yes_bid': m.get('yes_bid'),
                    'yes_ask': m.get('yes_ask'),
                    'last_price': m.get('last_price'),
                    'volume': m.get('volume'),
                    'close_time': m.get('close_time'),
                }
        except Exception as e:
            print(f"[WARN] market fetch for {coin}: {e}", file=sys.stderr)
    return markets


def parse_journal():
    """Parse trade journal for settled trades."""
    rows = []
    if not os.path.exists(JOURNAL_PATH):
        return rows
    with open(JOURNAL_PATH) as f:
        for line in f:
            try:
                d = json.loads(line.strip())
                if d.get('settled') and d.get('pnl_dollars') is not None:
                    rows.append(d)
            except Exception:
                pass
    return rows


def compute_trade_stats(trades):
    wins = [t for t in trades if t['pnl_dollars'] > 0]
    losses = [t for t in trades if t['pnl_dollars'] < 0]
    total_pnl = round(sum(t['pnl_dollars'] for t in trades), 2)
    wr = round(len(wins) / max(len(trades), 1) * 100, 1)
    avg_win = round(sum(t['pnl_dollars'] for t in wins) / max(len(wins), 1), 2)
    avg_loss = round(sum(t['pnl_dollars'] for t in losses) / max(len(losses), 1), 2)
    gross_profit = sum(t['pnl_dollars'] for t in wins)
    gross_loss = abs(sum(t['pnl_dollars'] for t in losses))
    pf = round(gross_profit / max(gross_loss, 0.01), 2)

    streak = 0
    for t in reversed(trades):
        if t['pnl_dollars'] > 0:
            streak += 1
        else:
            break

    daily_pnl = defaultdict(float)
    for t in trades:
        et = t.get('entry_ts')
        if et:
            day = datetime.fromtimestamp(et / 1000, tz=timezone.utc).strftime('%b %d')
            daily_pnl[day] += t['pnl_dollars']
    daily = [{'day': k, 'pnl': round(v, 2)} for k, v in sorted(daily_pnl.items())]

    cumulative = []
    running = 0.0
    last_ts = None
    for t in trades:
        running += t['pnl_dollars']
        et = t.get('entry_ts')
        if et and et > 0:
            last_ts = et / 1000
        elif t.get('settle_ts') and t['settle_ts'] > 0:
            last_ts = t['settle_ts'] / 1000
        if last_ts:
            cumulative.append({'ts': last_ts, 'pnl': round(running, 2)})

    recent = []
    for t in trades[-30:]:
        recent.append({
            'coin': t.get('asset', '?'),
            'side': t['side'],
            'pnl': round(t['pnl_dollars'], 2),
            'won': t['pnl_dollars'] > 0,
            'strategy': t.get('strategy', '?'),
        })

    by_coin = defaultdict(lambda: {'w': 0, 'l': 0, 'pnl': 0.0})
    for t in trades:
        c = t.get('asset', '?')
        if t['pnl_dollars'] > 0:
            by_coin[c]['w'] += 1
        else:
            by_coin[c]['l'] += 1
        by_coin[c]['pnl'] += t['pnl_dollars']
    coin_stats = []
    for c, v in sorted(by_coin.items(), key=lambda x: x[1]['pnl'], reverse=True):
        coin_stats.append({
            'coin': c, 'w': v['w'], 'l': v['l'],
            'pnl': round(v['pnl'], 2),
            'wr': round(v['w'] / max(v['w'] + v['l'], 1) * 100),
            'trades': v['w'] + v['l'],
        })

    by_side = defaultdict(lambda: {'w': 0, 'l': 0, 'pnl': 0.0})
    for t in trades:
        s = t['side']
        if t['pnl_dollars'] > 0:
            by_side[s]['w'] += 1
        else:
            by_side[s]['l'] += 1
        by_side[s]['pnl'] += t['pnl_dollars']
    side_stats = []
    for s, v in sorted(by_side.items()):
        side_stats.append({
            'side': s, 'w': v['w'], 'l': v['l'],
            'pnl': round(v['pnl'], 2),
            'wr': round(v['w'] / max(v['w'] + v['l'], 1) * 100),
        })

    by_strat = defaultdict(lambda: {'w': 0, 'l': 0, 'pnl': 0.0})
    for t in trades:
        st = t.get('strategy', '?')
        if t['pnl_dollars'] > 0:
            by_strat[st]['w'] += 1
        else:
            by_strat[st]['l'] += 1
        by_strat[st]['pnl'] += t['pnl_dollars']
    strat_stats = []
    for s, v in sorted(by_strat.items(), key=lambda x: x[1]['pnl'], reverse=True):
        strat_stats.append({
            'strategy': s, 'w': v['w'], 'l': v['l'],
            'pnl': round(v['pnl'], 2),
            'wr': round(v['w'] / max(v['w'] + v['l'], 1) * 100),
        })

    return {
        'total_trades': len(trades), 'wins': len(wins), 'losses': len(losses),
        'wr': wr, 'total_pnl': total_pnl, 'avg_win': avg_win, 'avg_loss': avg_loss,
        'profit_factor': pf, 'streak': streak, 'daily_pnl': daily,
        'cumulative_pnl': cumulative, 'recent_trades': recent,
        'coin_breakdown': coin_stats, 'side_breakdown': side_stats,
        'strategy_breakdown': strat_stats,
    }


def main():
    print("Fetching Kalshi portfolio data...", file=sys.stderr)

    balance = fetch_balance()
    positions = fetch_positions()
    orders = fetch_orders()
    markets = fetch_markets()
    trades = parse_journal()
    stats = compute_trade_stats(trades)

    open_positions = []
    for p in positions:
        pos = {
            'ticker': p.get('ticker', '?'),
            'title': p.get('title', ''),
            'yes_count': p.get('yes_count', p.get('position', 0)),
            'no_count': p.get('no_count', 0),
            'avg_price': p.get('average_price', p.get('avg_price')),
            'cost_basis': p.get('cost_basis', p.get('total_cost')),
            'current_value': p.get('current_value'),
            'unrealized_pnl': p.get('unrealized_pnl'),
            'settlement_status': p.get('settlement_status', 'unsettled'),
            'close_time': p.get('close_time'),
        }
        ticker = pos['ticker']
        for coin in COINS:
            if coin in ticker.upper():
                pos['coin'] = coin
                break
        open_positions.append(pos)

    output = {
        'ts': int(time.time()),
        'ts_iso': datetime.now(timezone.utc).isoformat(),
        'balance': balance,
        'open_positions': open_positions,
        'position_count': len(open_positions),
        'resting_orders': len(orders),
        'orders': orders[:20],
        'markets': markets,
        'coins': COINS,
        'stats': stats,
    }

    with open(OUT_PATH, 'w') as f:
        json.dump(output, f, indent=2, default=str)

    print(f"Wrote {OUT_PATH}", file=sys.stderr)
    print(f"  Balance: ${balance}", file=sys.stderr)
    print(f"  Open positions: {len(open_positions)}", file=sys.stderr)
    print(f"  Resting orders: {len(orders)}", file=sys.stderr)
    print(f"  Markets tracked: {len(markets)}/{len(COINS)}", file=sys.stderr)
    print(f"  Settled trades: {stats['total_trades']} (WR {stats['wr']}%)", file=sys.stderr)


if __name__ == '__main__':
    main()
